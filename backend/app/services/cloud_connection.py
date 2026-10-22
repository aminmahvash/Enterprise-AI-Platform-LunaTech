"""Per-principal Gemini configuration, encrypted with current-user Windows DPAPI."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from app.providers.base import ModelServiceError


def _crypt(value, decrypt=False):
    if os.name != 'nt':
        raise ModelServiceError('CLOUD_STORE_UNAVAILABLE','ذخیرهٔ امن این استقرار به Windows DPAPI نیاز دارد.',503)
    class Blob(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    buffer=ctypes.create_string_buffer(value)
    source=Blob(len(value),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    result=Blob()
    library=ctypes.WinDLL('crypt32',use_last_error=True)
    function=library.CryptUnprotectData if decrypt else library.CryptProtectData
    function.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    function.restype=wintypes.BOOL
    if not function(ctypes.byref(source),None,None,None,None,1,ctypes.byref(result)):
        raise ModelServiceError('CLOUD_STORE_CRYPTO_FAILED','خواندن یا رمزگذاری امن اتصال ممکن نیست؛ کلید را دوباره در تنظیمات ثبت کنید.',503)
    try: return ctypes.string_at(result.data,result.size)
    finally:
        free=ctypes.WinDLL('kernel32').LocalFree
        free.argtypes=[ctypes.c_void_p];free.restype=ctypes.c_void_p
        free(result.data)


class CloudConnectionStore:
    def __init__(self,settings):
        self.root=Path(settings.data_dir)/'private_cloud'

    def _path(self,principal):
        if principal is None:
            raise ModelServiceError('CLOUD_IDENTITY_REQUIRED','هویت معتبر برای اتصال ابری لازم است.',403)
        return self.root/(hashlib.sha256(principal.pair_key().encode()).hexdigest()+'.bin')

    def read(self,principal):
        path=self._path(principal)
        try:
            if not path.exists(): return None
            value=json.loads(_crypt(path.read_bytes(),decrypt=True))
            if (value.get('provider')!='gemini' or type(value.get('enabled')) is not bool
                    or not isinstance(value.get('api_key'),str) or not value['api_key']
                    or not isinstance(value.get('model'),str)
                    or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',value['model'])
                    or value['api_key'] in value['model']): raise ValueError()
            return value
        except ModelServiceError: raise
        except (OSError,ValueError,TypeError,AttributeError):
            raise ModelServiceError('CLOUD_STORE_INVALID','تنظیمات اتصال ابری قابل خواندن نیست.',503) from None

    def public(self,principal):
        value=self.read(principal)
        return {'provider':'gemini','model':value['model'] if value else '',
                'enabled':value['enabled'] if value else False,'key_present':bool(value),
                'storage':'Windows DPAPI / backend','scope':'current_message_only'}

    def save(self,principal,payload):
        if (not isinstance(payload,dict) or set(payload)-{'provider','model','api_key','enabled'}
                or payload.get('provider')!='gemini' or type(payload.get('enabled')) is not bool
                or not isinstance(payload.get('model'),str)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',payload['model'])
                or not isinstance(payload.get('api_key',''),str)):
            raise ModelServiceError('CLOUD_CONFIG_INVALID','فیلدهای اتصال معتبر نیستند.',400)
        key=payload.get('api_key','')
        if not key:
            previous=self.read(principal)
            key=previous['api_key'] if previous else ''
        if not key or len(key)>8192 or key in payload['model']:
            raise ModelServiceError('CLOUD_KEY_INVALID','کلید و نام مدل معتبر را در تنظیمات وارد کنید.',400)
        encrypted=_crypt(json.dumps({**payload,'api_key':key}).encode())
        target=self._path(principal); temporary=None
        try:
            self.root.mkdir(parents=True,exist_ok=True)
            fd,temporary=tempfile.mkstemp(dir=self.root,suffix='.tmp')
            with os.fdopen(fd,'wb') as stream: stream.write(encrypted)
            os.replace(temporary,target);temporary=None
        except OSError:
            raise ModelServiceError('CLOUD_STORE_WRITE_FAILED','ذخیرهٔ امن اتصال ممکن نیست.',503) from None
        finally:
            if temporary:
                try: Path(temporary).unlink(missing_ok=True)
                except OSError: pass
        return self.public(principal)


def connection_models(models,settings,principal):
    rows=[m for m in models if m['provider']!='gemini']
    try: public=CloudConnectionStore(settings).public(principal)
    except ModelServiceError:
        # Broken cloud storage must not make the local model unusable. A
        # persisted Gemini selection stays invalid; it never becomes local.
        return rows
    if public['model']:
        rows.append({'id':public['model'],'provider':'gemini','display':public['model']+' — Gemini، چت آزاد',
                     'available':public['enabled'] and public['key_present'],'capabilities':['chat'],
                     'reason':'' if public['enabled'] else 'اتصال در تنظیمات غیرفعال است.'})
    return rows
