"""Actual event photos only, registered by an editor and rights-checked at use."""
import hashlib
from html import unescape
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

SOURCE="https://commons.wikimedia.org"
LICENSES={
    "cc0":("CC0 1.0","https://creativecommons.org/publicdomain/zero/1.0/"),
    "cc-by-4.0":("CC BY 4.0","https://creativecommons.org/licenses/by/4.0/"),
    "cc-by-sa-4.0":("CC BY-SA 4.0","https://creativecommons.org/licenses/by-sa/4.0/"),
}
AGENT="EskisehirNewsReview/2.0 (one opted-in event photo check; GitHub Haber-Takip-Bot)"
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def safe_get(url,host,max_bytes):
    p=urlsplit(url)
    if p.scheme!="https" or p.netloc!=host:
        raise ValueError("İzinli fotoğraf sunucusu değil")
    with build_opener(NoRedirect).open(Request(url, headers={"User-Agent":AGENT}),timeout=12) as r:
        b=r.read(max_bytes+1)
    if len(b)>max_bytes:
        raise ValueError("Boyut sınırı")
    return b

def clean(v,limit):
    v=" ".join(unescape(re.sub(r"<[^>]*>"," ",v or "")).split())
    return v if 1<=len(v)<=limit and not re.search(r"[@\x00-\x1f\x7f]|\+?[0-9][0-9 ()-]{8,}",v) else ""

def commons(entry):
    title=entry.get("commons_file","")
    if not isinstance(title,str) or not re.fullmatch(r"File:[^|#?\x00-\x1f]{1,210}\.(?:jpeg|jpg|png)",title,re.I):
        raise ValueError("Tam fotoğraf sayfası gerekli")
    params=urlencode({"action":"query","prop":"imageinfo","iiprop":"url|extmetadata|mime|size|sha1",
                      "titles":title,"format":"json","formatversion":"2","maxlag":5})
    r=json.loads(safe_get(SOURCE+"/w/api.php?"+params,"commons.wikimedia.org",240_000))
    [p]=r["query"]["pages"]
    [item]=p["imageinfo"]
    ex=item["extmetadata"]
    v=lambda key:ex.get(key,{}).get("value","")
    lic=entry.get("license")
    if lic not in LICENSES:
        raise ValueError("İzinli lisans yok")
    _,license_url=LICENSES[lic]
    raw_license=v("LicenseUrl").replace("http://","https://")
    live=urlsplit(raw_license)
    if live.scheme!="https" or live.netloc!="creativecommons.org" or live.query or live.fragment:
        raise ValueError("Lisansın resmi sayfası bulunamadı")
    lp=re.sub(r"/deed(?:\.[a-zA-Z0-9-]{1,16})?/?$","/",live.path)
    license_live="https://creativecommons.org"+lp.rstrip("/")+"/"
    usages=v("Restrictions")
    author=clean(v("Artist"),175)
    if license_live!=license_url or not author or usages:
        raise ValueError("Atıf veya yeniden kullanım izni doğrulanamadı")
    names={LICENSES[lic][0],LICENSES[lic][0]+" International"}
    if lic=="cc0":
        names.add("CC0")
    if v("LicenseShortName") not in names:
        raise ValueError("Lisans eşleşmiyor")
    if v("Copyrighted").casefold() not in ("true","false"):
        raise ValueError("Hak bildirimi eksik")
    if item["mime"] not in ("image/jpeg","image/png") or not 1 <= item["size"] <= 8_000_000:
        raise ValueError("Fotoğraf tipi/boyutu desteklenmiyor")
    raw=safe_get(item["url"],"upload.wikimedia.org",8_000_000)
    if len(raw)!=item["size"] or hashlib.sha1(raw).hexdigest()!=item["sha1"].zfill(40):
        raise ValueError("Fotoğraf dosyası kaynak kaydıyla eşleşmedi")
    if hashlib.sha256(raw).hexdigest()!=entry.get("sha256"):
        raise ValueError("Editörün gördüğü fotoğraf değişmiş")
    return raw, {"file":p["title"],"author":author,"license":LICENSES[lic][0],"license_url":license_url,
                 "url":SOURCE+"/wiki/"+quote(p["title"].replace(" ","_"),safe=":"),
                 "content_sha256":entry["sha256"],"changes":"Boyutlandırıldı, EXIF kaldırıldı ve gerekirse düz kenar dolgusu kullanıldı; kırpılmadı."}

def convert(raw,path):
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS=24_000_000
    with Image.open(BytesIO(raw)) as im:
        if im.format not in ("JPEG","PNG") or im.width*im.height>24_000_000 or min(im.size)<400 or getattr(im,"is_animated",False):
            raise ValueError("Fotoğraf kalitesi/biçimi")
        original=ImageOps.exif_transpose(im).convert("RGB")
        scaled=ImageOps.contain(original,(1080,1350),Image.Resampling.LANCZOS)
        frame=Image.new("RGB",(1080,1350),"#171717")
        frame.paste(scaled,((1080-scaled.width)//2,(1350-scaled.height)//2))
        frame.save(path,format="JPEG",quality=92,optimize=True)
    with Image.open(path) as check:
        assert check.size==(1080,1350) and not check.getexif()
        check.verify()

def prepare(event,folder,catalog_path):
    if event.get("demo"):
        return []
    entryset=json.loads(catalog_path.read_text()).get(event["id"],[])
    valid=[]
    seen=set()
    for entry in entryset[:4]:
        # Registration certifies this particular photo is of this exact event, not
        # archival/stock/representative or AI, and privacy/depicted persons checked.
        if (not entry.get("exact_event_reviewed") is True
                or not entry.get("no_ai_or_archival") is True
                or not entry.get("privacy_reviewed") is True
                or not entry.get("event_source") in [s["url"] for s in event["sources"]]
                or entry.get("event_timestamp")!=event["timestamp"] or entry.get("sha256") in seen):
            continue
        path=folder/f"foto-{len(valid)+1:02d}.jpg"
        try:
            raw, meta=commons(entry)
            convert(raw,path)
            meta["filename"]=path.name
        except Exception:
            path.unlink(missing_ok=True)
            print("Fotoğraf hak/dosya denetiminden geçmedi; dışarı atlandı.")
        else:
            seen.add(entry["sha256"])
            valid.append(meta)
    return valid

def make_editorial_card(path, title, label, source, time_text):
    """Original plain typesetting, no generative imagery or newspaper impersonation."""
    from PIL import Image, ImageDraw, ImageFont
    canvas=Image.new("RGB",(1080,1350),"#F7F3E9")
    d=ImageDraw.Draw(canvas)
    ink="#171D20"
    accent="#A32330" if label=="SON DAKİKA" else "#22435B"
    colors={"label":accent,"secondary":"#465760","rule":"#CAD0D0"}
    def font(name,n):
        return ImageFont.truetype(name,n)
    sans="DejaVuSans.ttf"
    bold="DejaVuSans-Bold.ttf"
    serif="DejaVuSerif-Bold.ttf"
    def put(x,y,s,f,fill=ink):
        d.text((x,y),s,font=f,fill=fill,anchor="lt")
    d.rectangle((0,0,1080,19),fill=accent)
    put(84,88,"ESKİŞEHİR",font(bold,53))
    put(86,154,"YEREL HABER",font(sans,24),colors["secondary"])
    d.line((84,226,996,226),fill=colors["rule"],width=3)
    flag=font(bold,29)
    flag_w=round(d.textlength(label,font=flag))+58
    d.rounded_rectangle((84,294,84+flag_w,359),radius=6,fill=accent)
    put(112,311,label,flag,"#FFFFFF")
    def wrap(s,f):
        lines=[]
        curr=""
        for w in s.split():
            trial=(curr+" "+w).strip()
            if curr and d.textlength(trial,font=f)>912:
                lines.append(curr)
                curr=w
            else:
                curr=trial
        return lines+[curr]
    size=89
    while size>=51:
        tf=font(serif,size)
        lines=wrap(title,tf)
        if len(lines)<=4 and all(d.textlength(li,font=tf)<=912 for li in lines):
            break
        size-=2
    else:
        raise ValueError("Başlık haber kartına sığmadı")
    y=414
    for line in lines:
        put(80,y,line,tf)
        y+=size+17
    d.line((84,971,996,971),fill=colors["rule"],width=3)
    put(84,1023,"KAYNAK",font(bold,21),colors["secondary"])
    put(84,1061,source,font(bold,34))
    put(84,1116,time_text,font(sans,30),colors["secondary"])
    put(84,1246,"HABER KARTI  /  FOTOĞRAF İÇERMEZ",font(bold,21),colors["secondary"])
    canvas.save(path,format="JPEG",quality=94,optimize=True)
    with Image.open(path) as check:
        assert check.size==(1080,1350) and not check.getexif()
        check.verify()
