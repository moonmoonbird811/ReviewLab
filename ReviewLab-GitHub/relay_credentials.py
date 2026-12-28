"""ReviewLab-specific generic credential, current Windows account only."""
import ctypes as ct
from ctypes import wintypes as wt
import os

TARGET='ReviewLab/RelayRouter/api.relayrouter.ai'
MODEL='RelayRouter/deepseek-v4.1-flash'

class Credential(ct.Structure):
    _fields_=[('flags',wt.DWORD),('kind',wt.DWORD),('target',wt.LPWSTR),
              ('comment',wt.LPWSTR),('written',wt.FILETIME),('size',wt.DWORD),
              ('blob',ct.c_void_p),('persist',wt.DWORD),('count',wt.DWORD),
              ('attributes',ct.c_void_p),('alias',wt.LPWSTR),('user',wt.LPWSTR)]

def stored():
    if os.name!='nt':return ''
    dll=ct.WinDLL('Advapi32',use_last_error=True)
    ptr=ct.POINTER(Credential)()
    if not dll.CredReadW(ct.c_wchar_p(TARGET),1,0,ct.byref(ptr)):return ''
    try:return ct.string_at(ptr.contents.blob,ptr.contents.size).decode('utf-16-le')
    finally:dll.CredFree(ptr)

def get_key():
    return stored() or os.getenv('TEXTILEQA_LLM_API_KEY','').strip()

if __name__=='__main__':
    from getpass import getpass
    key=getpass('RelayRouter key: ').strip()
    if not key.startswith('sk-') or not key.isascii():raise SystemExit('Invalid key format')
    buf=ct.create_string_buffer(key.encode('utf-16-le'))
    cred=Credential(kind=1,target=TARGET,size=len(buf)-1,blob=ct.addressof(buf),persist=2,user='ReviewLab')
    if not ct.WinDLL('Advapi32',use_last_error=True).CredWriteW(ct.byref(cred),0):
        raise ct.WinError(ct.get_last_error())
    if stored()!=key:raise SystemExit('Verification failed')
    print('Windows credential saved and verified')
