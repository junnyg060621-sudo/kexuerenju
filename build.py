"""Build from a clean checkout with Python 3.13, .NET Framework and Inno Setup 6."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import os
import sys
import urllib.request
import zipfile

base = Path(__file__).resolve().parent
os.chdir(base)
target = base/'stage'/'科学忍具'
target.mkdir(parents=True, exist_ok=False)
out = base/'out'
out.mkdir(exist_ok=True)
source = 'https://www.python.org/ftp/python/3.13.13/python-3.13.13-embed-amd64.zip'
runtime = Path(sys.argv[2]) if len(sys.argv)>2 else Path(source.split('/')[-1])
if not runtime.exists():
    urllib.request.urlretrieve(source, runtime)
if hashlib.sha256(runtime.read_bytes()).hexdigest() != '8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55':
    raise ValueError("Unexpected CPython archive")
with zipfile.ZipFile(runtime) as package:
    package.extractall(target/'runtime')
(target/'runtime/python313._pth').write_text('python313.zip\n.\n..\n', encoding='ascii')
files = [Path(s) for s in ['LICENSE','README.md','run.py','runtime.py','requirements.txt',
                         'wheels.json','Launcher.cs','build.py','setup.iss','ChineseSimplified.isl',
                         'src/features.json','src/assets/ban/catalog.json','test_release.py']]
files.extend(sorted(Path('src').glob('*.py')))
files.extend(Path('prototype')/s for s in ('app.js','desktop.js','style.css','layout.html',
                                         'logo.png','ninju.ico','ninju.svg','landscape.svg'))
for p in files:
    (target/p).parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(p,target/p)
csc = Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
subprocess.run([str(csc),'/nologo','/target:winexe','/platform:x64','/codepage:65001',
                '/win32icon:prototype/ninju.ico','/out:'+str(target/'科学忍具.exe'),'Launcher.cs'],check=True)
subprocess.run([sys.argv[1] if len(sys.argv)>1 else 'ISCC.exe','/Q','setup.iss'],check=True)
portable = out/'Kexuerenju-Portable-Beta5-x64.zip'
with zipfile.ZipFile(portable,'w',compression=8) as archive:
    for path in sorted(target.rglob('*')):
        if path.is_file():
            archive.write(path, path.relative_to(target.parent))
with zipfile.ZipFile(portable) as archive:
    if archive.testzip():
        raise ValueError('Invalid archive')
with (out/'SHA256SUMS.txt').open('w',encoding='ascii',newline='\n') as sums:
    for path in [portable,out/'Kexuerenju-Setup-Beta5-x64.exe']:
        sums.write(hashlib.sha256(path.read_bytes()).hexdigest()+'  '+path.name+'\n')

