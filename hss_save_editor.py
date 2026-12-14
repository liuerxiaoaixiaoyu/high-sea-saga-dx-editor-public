from pathlib import Path
from datetime import datetime
import os, struct, subprocess, tempfile, tkinter as tk
from tkinter import ttk, filedialog, messagebox

def find_save_root():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
            steam = Path(winreg.QueryValueEx(key, 'SteamPath')[0])
    except OSError:
        return None
    folder = steam / 'steamapps/common/High Sea Saga DX/saves'
    return folder if folder.is_dir() else None

ROOT = find_save_root()
NAMES = ('金币', '体力', '奖牌', '物资', '体力上限', '物资上限')
CAP_INDEX = {1: 4, 3: 5}

def require(ok, msg='存档结构不匹配，已停止操作。'):
    if not ok:
        raise ValueError(msg)

def table_entry(n):
    for _ in range(8):
        n = (n >> 1) ^ (0 if n & 1 else 0xedb88320)
    return n

TABLE = tuple(map(table_entry, range(256)))

def checksum(data):
    n = 0xffffffff
    for v in data[8:]:
        n = TABLE[(n ^ v) & 255] ^ (n >> 8)
    return (n ^ 0xffffffff).to_bytes(8, 'big')

def transform(raw, account):
    key = int(account).to_bytes(8, 'little')
    return bytearray(v ^ key[i % 8] for i, v in enumerate(raw))

def unique(items, name):
    require(len(items) == 1, name + '记录无法唯一识别，未写入。')
    return items[0]

class Save:
    def __init__(self, raw, account):
        self.raw, self.account = raw, account
        d = self.data = transform(raw, account)
        require(len(d) > 500 and checksum(d) == d[:8], '原档校验失败，请检查账号目录和文件。')
        require(struct.unpack_from('>4i', d, 8) == (5, 0, 1, 44))
        def num(i): return struct.unpack_from('>i', d, i)[0]
        def skip(i):
            size = num(i)
            require(0 <= size <= 256)
            return i + 4 + size
        start = skip(264) + 16
        require(1400000000 < struct.unpack_from('>q', d, start)[0] < 5000000000)
        gold = start + 16
        pos = skip(skip(gold + 8))
        require(num(pos) == 0 and d[pos+4] == 0 and num(pos+5) == 2)
        supply = pos + 9
        require(d[supply+8:supply+13] == bytes.fromhex('0000000002'))
        stamina, medals = [], []
        for i in range(pos, len(d)-64):
            if d[i] not in (1, 5): continue
            if d[i] == 5 and num(i-3) == 5 and d[i-4] == 0:
                rank, xp, now, timer, extra = struct.unpack_from('>5q', d, i+1)
                if 1 <= rank <= 999 and 0 <= xp <= 100000000 and 0 <= now <= 9999 and 0 <= timer <= 10**14 and 0 <= extra <= 999 and num(i+41) >= 0 and num(i+41) < 10000:
                    stamina.append((i+17, 10 + rank//3 + extra))
            if d[i] == 1 and d[i-7:i+6] == bytes.fromhex('000000000000000101ffffffff'):
                length = num(i-11)
                if 42 <= length <= len(d)-i+7 and num(i+18) == num(i+22) == -1 and d[i+26] == 0 and num(i+27) == -1 and num(i+31) == 0 and 0 <= num(i+6) <= 9999:
                    medals.append(i+6)
        st, self.full = unique(stamina, '体力')
        medal = unique(medals,'奖牌')
        candidates = []
        for j in range(st + 53, medal - 48):
            if d[j-29:j-24] != b'\x00\x00\x00\x00\x06': continue
            bonus, built, pending, login, days = struct.unpack_from('>iiiqi', d, j)
            if (0 <= bonus <= 9999 and 0 <= built <= 999 and 0 <= pending <= 999
                    and 1400000000 < login < 4102444800 and 0 <= days <= 100000
                    and d[j+48] in (0,1)):
                candidates.append(j)
        supply_bonus = unique(candidates, '物资上限')
        self.fields = ((gold,'>q'), (st,'>q'), (medal,'>i'), (supply,'>i'),
                       (st+16,'>q'), (supply_bonus,'>i'))
        self.base = (0,0,0,0,self.full-struct.unpack_from('>q',d,st+16)[0],100)
        self.values = tuple(struct.unpack_from(fmt,d,i)[0]+base for (i,fmt),base in zip(self.fields,self.base))
        require(all(0 <= n <= 2147483647 for n in self.values))

    def edit(self, values):
        d = self.data.copy()
        values = tuple(values)
        if len(values)==4: values += self.values[4:]
        require(len(values)==6)
        for k, cap in CAP_INDEX.items():
            if values[cap] < self.values[cap] and values[k] > values[cap]:
                raise ValueError(f'{NAMES[k]}超过新上限，请点击补满或调低当前值。')
        limits = (99999999,values[4],9999,values[5],999,9999)
        for k, (i, fmt) in enumerate(self.fields):
            if values[k] != self.values[k]:
                require(self.base[k] <= values[k] <= limits[k], f'{NAMES[k]}必须在 {self.base[k]} 至 {limits[k]} 之间。')
                struct.pack_into(fmt, d, i, values[k]-self.base[k])
        d[:8] = checksum(d)
        raw = bytes(transform(d, self.account))
        require(Save(raw,self.account).values == tuple(values), '回读验证失败。')
        return raw

def commit(path, old, new, backups):
    require(path.name in ('0001','0002','0003','0004') and not path.is_symlink())
    require(path.read_bytes() == old, '存档已变化，请重新读取。')
    backups.mkdir(parents=True, exist_ok=True)
    backup = backups / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.bak')
    with backup.open('xb') as f: f.write(old)
    require(backup.read_bytes() == old, '备份失败。')
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(new)
        f.flush()
        os.fsync(f.fileno())
    tmp = Path(f.name)
    try:
        require(tmp.read_bytes() == new and path.read_bytes() == old, '文件变化，请重新读取。')
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)
    return backup

class Editor:
    def __init__(self, root):
        root.title('大海贼探险物语 DX  |  存档修改器')
        root.resizable(False, False)
        root.option_add('*Font', ('Microsoft YaHei UI',10))
        frame = ttk.Frame(root,padding=22); frame.pack()
        ttk.Label(frame,text='大海贼探险物语 DX',font=('Microsoft YaHei UI',16,'bold')).grid(row=0,columnspan=3,sticky='w')
        guide = (
            '1. 在游戏中保存进度并完全退出游戏。\n'
            '2. 核对存档编号、时间和当前值。默认读取最近的存档，\n'
            '    可点「选择存档」切换，或点「重新读取」放弃未写入的修改。\n'
            '3. 输入目标值或点击快捷按钮，不想修改的项目保持原值。\n'
            '4. 点击「备份并写入」，核对变化并确认，再启动游戏读档。\n\n'
            '设置上限与补满\n'
            '先输入目标上限，再点「补满体力」或「补满物资」。\n'
            '例如：将体力上限设为 100，物资上限设为 1000，再分别补满。\n'
            '只改上限不会自动补满。若再次调整上限，请重新点击补满。\n\n'
            '恢复备份\n'
            '每次写入前会自动备份。退出游戏后，选中对应存档，\n'
            '点击「恢复备份」并按时间选择备份。整个游戏进度都会回退。'
        )
        ttk.Button(frame,text='使用说明',command=lambda:messagebox.showinfo('使用说明',guide,parent=root)).grid(row=0,column=3)
        ttk.Label(frame,text='Steam 单机版  ·  请先存档并完全退出游戏，核对原值后再写入。').grid(row=1,columnspan=4,pady=10)
        self.slot = tk.StringVar(); self.entries=[]; self.labels=[]; self.save=None
        ttk.Label(frame,textvariable=self.slot).grid(row=2,columnspan=3,sticky='w')
        ttk.Button(frame,text='选择存档',command=self.choose).grid(row=2,column=3)
        for j,t in enumerate(('资源','当前值','目标值','快捷设置')):
            ttk.Label(frame,text=t).grid(row=3,column=j,pady=10)
        for j,(name,action) in enumerate(zip(NAMES,('设为 100 万','补满体力','设为 9999','补满物资','设为 100','设为 1000'))):
            ttk.Label(frame,text=name).grid(row=4+j,column=0,padx=12)
            v=tk.StringVar(); label=tk.StringVar();self.entries.append(v);self.labels.append(label)
            ttk.Label(frame,textvariable=label,width=13,anchor='center').grid(row=4+j,column=1)
            ttk.Entry(frame,textvariable=v,width=13,justify='center',state='readonly' if j==1 else 'normal').grid(row=4+j,column=2,padx=10)
            ttk.Button(frame,text=action,command=lambda k=j:self.quick(k)).grid(row=4+j,column=3,pady=5)
        ttk.Label(frame,text='先设置上限，再点补满。只改上限不会增加当前数量。').grid(row=10,columnspan=4,pady=10)
        ttk.Button(frame,text='重新读取',command=lambda:self.load(self.path) if self.save else self.choose()).grid(row=11,column=0,columnspan=2)
        ttk.Button(frame,text='恢复备份',command=lambda:self.apply(True)).grid(row=11,column=2)
        ttk.Button(frame,text='备份并写入',command=lambda:self.apply(False)).grid(row=11,column=3)
        paths=[p for p in ROOT.glob('*/000[1-4]') if p.is_file() and p.stat().st_size] if ROOT else []
        self.slot.set('请选择进度档')
        if paths:self.load(max(paths,key=lambda p:p.stat().st_mtime))

    def quick(self,k):
        if self.save:
            if k in CAP_INDEX:
                self.entries[k].set(self.entries[CAP_INDEX[k]].get())
            else:
                self.entries[k].set({0:1000000,2:9999,4:max(100,self.save.base[4]),5:1000}[k])

    def choose(self):
        p=filedialog.askopenfilename(initialdir=ROOT,title='选择数字账号文件夹中的 0001 至 0004')
        if p:self.load(Path(p))

    def load(self,p):
        try:
            require(p.name in ('0001','0002','0003','0004') and p.parent.name.isdecimal(),'请选择数字账号目录中的非空进度档。')
            save=Save(p.read_bytes(),p.parent.name)
            self.save,self.path=save,p
            self.backups=Path.home()/'HighSeaSagaBackups'/p.parent.name/p.name
            self.slot.set(f'{p.name}   ·   '+datetime.fromtimestamp(p.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S'))
            for j,n in enumerate(save.values):
                self.labels[j].set(f'{n} / {save.full}' if j==1 else n); self.entries[j].set(n)
        except Exception as e:
            self.save=None;self.slot.set('无法读取，请重新选择')
            for v in self.entries+self.labels:v.set('')
            messagebox.showerror('读取失败',str(e))

    def apply(self,restore):
        if not self.save:return
        try:
            if restore:
                require(self.backups.exists(),'该存档还没有备份。')
                p=filedialog.askopenfilename(initialdir=self.backups,filetypes=[('存档备份','*.bak')])
                if not p:return
                require(Path(p).resolve().parent==self.backups.resolve(),'请选择本槽位的备份。')
                raw=Path(p).read_bytes(); values=Save(raw,self.path.parent.name).values
            else:
                values=tuple(int(v.get()) for v in self.entries);raw=self.save.edit(values)
            require(raw!=self.save.raw,'没有变化，无需写入。')
            details='\n'.join(f'{k}：{a} → {b}' for k,a,b in zip(NAMES,self.save.values,values) if a!=b)
            if restore:details='恢复整个存档，游戏进度也将回退。\n'+details
            if not messagebox.askyesno('确认已退出游戏',f'{self.path}\n{details}\n\n备份当前文件并继续？'):return
            tasks=subprocess.check_output(['tasklist','/FI','IMAGENAME eq KairoGames.exe','/FO','CSV'],creationflags=subprocess.CREATE_NO_WINDOW)
            require(b'kairogames.exe' not in tasks.lower(),'请先完全退出游戏。')
            bak=commit(self.path,self.save.raw,raw,self.backups)
            self.load(self.path);messagebox.showinfo('已写入',f'原档已备份到：\n{bak}')
        except Exception as e:messagebox.showerror('操作提示',str(e))

if __name__=='__main__':
    root=tk.Tk();Editor(root);root.mainloop()
