"""Send a generated video only to an explicitly configured personal chat."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def sender(out):
    token=os.environ["TELEGRAM_BOT_TOKEN"]
    chat=os.environ["TELEGRAM_CHAT_ID"]
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}",token) or not re.fullmatch(r"[1-9][0-9]{1,19}",chat):
        raise ValueError("Telegram özel sohbet ayarları geçersiz")
    base="https://api.telegram.org/bot"+token+"/"
    opener=build_opener(NoRedirect)
    def api(method,data,mime):
        try:
            with opener.open(Request(base+method,data=data,headers={"Content-Type":mime}),timeout=30) as r:
                payload=json.loads(r.read(100_000))
        except (HTTPError,URLError,TimeoutError) as e:
            raise RuntimeError("Telegram isteği doğrulanamadı. Otomatik yeniden gönderilmedi.") from None
        if not payload.get("ok"):
            raise RuntimeError("Telegram teslimi doğrulanamadı")
        return payload["result"]
    identity=api("getChat",json.dumps({"chat_id":int(chat)}).encode(),"application/json")
    if identity.get("type")!="private" or identity.get("id")!=int(chat):
        raise ValueError("Yalnız kişisel Telegram sohbeti kabul edilir")
    for movie in sorted(out.glob("*/video.mp4")):
        if movie.stat().st_size>12*1024*1024:
            raise ValueError("Dosya özel teslim sınırını aşıyor")
        m=json.loads((movie.parent/"haber.json").read_text())
        if not m.get("taslak"):
            raise ValueError("Yalnızca taslaklar kabul edilir")
        caption=("İNCELEME TASLAĞI\n"+(movie.parent/"aciklama.txt").read_text())[:950]
        boundary=secrets.token_hex(24)
        chunks=[]
        for name,value in {"chat_id":chat,"caption":caption,"supports_streaming":"true","protect_content":"true"}.items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="video"; filename="haber.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode(),
                       movie.read_bytes(),f"\r\n--{boundary}--\r\n".encode()])
        result=api("sendVideo",b"".join(chunks),"multipart/form-data; boundary="+boundary)
        if not result.get("message_id") or result.get("chat",{}).get("id")!=int(chat):
            raise RuntimeError("Telegram teslim kaydı doğrulanamadı")
        print("Telegram kişisel taslak teslimi doğrulandı.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    try:
        sender(p.parse_args().out)
    except Exception:
        raise SystemExit("Telegram teslimi doğrulanamadı; anahtarları, kişisel sohbeti ve çalıştırma günlüğünü kontrol et.") from None
