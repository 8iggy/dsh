from pathlib import Path
import os, queue, threading, time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk
from prompt import rewrite


def work(q, spec, preview, stop, renderer=None):
    raw, edited, ref, mask, strength = spec
    try:
        if stop.is_set(): return
        if edited:
            text, source = edited, '沿用英文'
        else:
            text, source = rewrite(raw, editing=bool(ref))
        if not stop.is_set():
            q.put(('prompt', (text, source)))
            if not preview:
                if renderer is None:
                    from engine import render as renderer
                if not stop.is_set():
                    kw = {'offload': bool(ref), 'vae_tiling': bool(ref)}
                    q.put(('image', renderer(text, ref, mask, strength, stop, **kw)))
    except Exception as exc:
        if not stop.is_set():
            q.put(('error', str(exc)))
    finally:
        q.put(('done', None))


def can_scroll(enabled, busy, last, current, bottom):
    return enabled and not busy and last is not None and current == last and bottom >= .98


class Studio:
    def __init__(self, root):
        self.root = root
        root.title('岚 · 本地画廊  /  SDXL')
        root.geometry('1050x740'); root.minsize(860,650)
        root.option_add('*Font', '{Microsoft YaHei UI} 10')
        self.events = queue.Queue(); self.stop = threading.Event()
        self.busy = self.closing = False
        self.last = self.origin = self.ref = self.mask = None
        self.cards = []; self.total = 0
        left = ttk.Frame(root, padding=16); left.pack(side='left', fill='y')
        self.inputs = []
        def label(s): ttk.Label(left,text=s).pack(anchor='w',pady=(6,3))
        def btn(parent, title, fn):
            w = ttk.Button(parent,text=title,command=fn); w.pack(side='left',padx=(0,4)); self.inputs.append(w)
        def row():
            w = ttk.Frame(left); w.pack(anchor='w',pady=5); return w
        def box(h):
            w = tk.Text(left,height=h,width=39,wrap='word',undo=True,padx=6,pady=5); w.pack(fill='x'); self.inputs.append(w); return w
        label('01   想画什么？改图时描述想要的结果')
        self.raw = box(4)
        btn(row(),'只改写，不出图',lambda:self.start(True))
        label('02   英文提示词 · 可以直接修改')
        self.en = box(5)
        label('03   参考图（可选）')
        r = row(); btn(r,'选择原图',lambda:self.choose(False)); btn(r,'添加蒙版',lambda:self.choose(True)); btn(r,'清除图片',lambda:self.set_ref(None))
        self.info = ttk.Label(left,text='未选图 · 文字生图',wraplength=320); self.info.pack(anchor='w')
        self.strength = tk.DoubleVar(value=.45)
        self.slider = tk.Scale(left,from_=.15,to=.9,resolution=.05,variable=self.strength,orient='horizontal',label='改动幅度   小：保留原图    大：自由改动')
        self.slider.pack(fill='x'); self.inputs.append(self.slider)
        self.auto = tk.BooleanVar(value=False)
        ttk.Checkbutton(left,text='向下滚到底，再生成一张',variable=self.auto).pack(anchor='w',pady=6)
        r = row(); btn(r,'生成一张',self.start)
        ttk.Button(r,text='停止',command=self.cancel).pack(side='left')
        ttk.Button(r,text='打开目录',command=lambda:os.startfile(Path(__file__).resolve().parents[1] / 'local-sd' / 'output')).pack(side='left',padx=4)
        self.status = tk.StringVar(value='直接填中文即可。开启续图后，在右侧向下滚动。')
        ttk.Label(left,textvariable=self.status,wraplength=320).pack(anchor='w',pady=8)
        bar = ttk.Scrollbar(root); bar.pack(side='right',fill='y')
        self.canvas = c = tk.Canvas(root,bg='#edf0f4',highlightthickness=0,yscrollcommand=bar.set)
        c.pack(fill='both',expand=True); bar.configure(command=c.yview)
        self.feed = ttk.Frame(c); self.win=c.create_window(0,0,anchor='nw',window=self.feed)
        self.feed.bind('<Configure>',lambda e:c.configure(scrollregion=c.bbox('all')))
        c.bind('<Configure>',lambda e:c.itemconfigure(self.win,width=e.width))
        root.bind_all('<MouseWheel>',self.wheel)
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.poll()

    def choose(self,mask):
        if mask and not self.ref:
            self.status.set('请先选择原图。'); return
        p=filedialog.askopenfilename(filetypes=[('图片','*.png *.jpg *.jpeg *.webp')])
        if not p: return
        if mask:
            self.mask=Path(p); self.info.configure(text=f'{self.ref.name} · 蒙版 {self.mask.name}'); self.last=None
        else: self.set_ref(Path(p))

    def set_ref(self,path):
        if self.busy: return
        self.ref=path; self.mask=self.last=None
        self.info.configure(text=path.name if path else '未选图 · 文字生图')

    def spec(self):
        raw=self.raw.get('1.0','end').strip(); en=self.en.get('1.0','end').strip()
        if self.origin is not None and (raw,self.ref)!=self.origin and en==self.previous and raw:
            en=''
        return raw,en,self.ref,self.mask,round(self.strength.get(),2)

    def wheel(self,event):
        if not str(event.widget).startswith(str(self.canvas)): return
        self.canvas.yview_scroll(1 if event.delta<0 else -1,'units')
        if event.delta<0 and can_scroll(self.auto.get(), self.busy,self.last,self.spec(),self.canvas.yview()[1]): self.start()

    def start(self,preview=False):
        if self.busy or self.closing: return
        spec=self.spec()
        if preview and spec[0]: spec=(spec[0],'',*spec[2:])
        if not any(spec[:2]): self.status.set('先输入描述或英文提示词。'); return
        self.busy=True; self.last=None; self.stop=threading.Event(); self.preview=preview
        self.t0=time.monotonic(); self.phase='正在整理提示词'
        for w in self.inputs: w.configure(state='disabled')
        threading.Thread(target=work,args=(self.events,spec,preview,self.stop),daemon=True).start()

    def cancel(self):
        self.auto.set(False); self.last=None; self.stop.set(); self.phase='正在停止'; self.status.set('续图已关闭')

    def close(self):
        self.closing=True; self.cancel()
        if not self.busy: self.root.destroy()

    def card(self,path,seed,secs):
        with Image.open(path) as im:
            im.thumbnail((530,515)); photo=ImageTk.PhotoImage(im)
        f=ttk.Frame(self.feed,padding=10); f.pack(fill='x',pady=4)
        view=ttk.Label(f,image=photo); view.image=photo; view.pack()
        view.bind('<Double-Button-1>',lambda e:os.startfile(str(path)))
        self.total+=1
        ttk.Label(f,text=f'第 {self.total} 张    ·    seed {seed}    ·    {secs:.1f} 秒').pack(side='left')
        ttk.Button(f,text='用这张做参考',command=lambda:self.set_ref(path)).pack(side='right')
        self.cards.append(f)
        if len(self.cards)>20: self.cards.pop(0).destroy()
        self.root.update_idletasks(); self.canvas.yview_moveto(1)

    def poll(self):
        while not self.events.empty():
            kind,v=self.events.get()
            if kind=='done':
                self.busy=False
                if self.closing: self.root.destroy(); return
                for w in self.inputs: w.configure(state='normal')
                if self.stop.is_set(): self.status.set('已停止')
            elif self.stop.is_set(): continue
            elif kind=='prompt':
                self.previous,source=v; self.origin=(self.spec()[0],self.ref)
                self.en.configure(state='normal'); self.en.delete('1.0','end'); self.en.insert('1.0',self.previous); self.en.configure(state='disabled')
                self.phase=source+' · 正在画图'; self.status.set(source+' · 可修改英文后再生成')
            elif kind=='image':
                try:
                    self.card(*v); self.last=self.spec(); self.status.set('已保存 · 双击图片打开原图')
                except Exception as exc: self.status.set(f'预览失败：{exc}')
            elif kind=='error':
                self.auto.set(False); self.status.set('任务停止'); messagebox.showerror('任务停止',v)
        if self.busy: self.status.set(f'{self.phase} · {int(time.monotonic()-self.t0)} 秒')
        self.root.after(140,self.poll)

if __name__=='__main__':
    root=tk.Tk(); Studio(root); root.mainloop()
