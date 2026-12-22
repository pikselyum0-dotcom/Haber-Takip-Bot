"""Actual event photos only, registered by an editor and rights-checked at use."""
import hashlib
from html import unescape
from io import BytesIO
import json
import os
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

def make_editorial_card(path, title, label, source, time_text, detail=None):
    """Dark news-grafik typography. No simulated photos, brand lookalikes or boilerplate."""
    from PIL import Image, ImageDraw, ImageFont
    canvas=Image.new("RGB",(1080,1350),"#0B111B")
    d=ImageDraw.Draw(canvas)
    red="#F3414C"
    white="#FCFCFD"
    muted="#ADB8C6"
    def font(n,bold=True):
        name="DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        roots=[os.environ.get("NEWS_FONT_DIR"),"/usr/share/fonts/truetype/dejavu"]
        for root in filter(None,roots):
            file=Path(root)/name
            if file.is_file():
                return ImageFont.truetype(str(file),n)
        return ImageFont.truetype(name,n)
    def put(x,y,txt,f,fill=white):
        d.text((x,y),txt,font=f,fill=fill,anchor="lt")
    upper=lambda v:v.translate(str.maketrans("iı","İI")).upper()
    d.polygon([(750,0),(1080,0),(1080,334)],fill="#111A28")
    d.polygon([(938,0),(1080,0),(1080,140)],fill="#1B2A3B")
    d.rectangle((0,0,1080,13),fill=red)
    d.rounded_rectangle((69,66,152,149),12,fill=red)
    d.text((110,107),"26",font=font(45),fill="#FFFFFF",anchor="mm")
    put(175,82,"ESKİŞEHİR ŞİMDİ",font(38))
    d.line((69,181,1011,181),fill="#2A3B50",width=3)
    tagfont=font(32)
    tag_width=min(475,round(d.textlength(label,font=tagfont))+55)
    d.rounded_rectangle((69,222,69+tag_width,285),8,fill=red if label=="SON DAKİKA" else "#1B2A3F")
    put(96,238,label,tagfont,white)
    if label=="ÖRNEK":
        put(69,313,"GERÇEK HABER DEĞİL",font(33),red)
    condensed=.86
    caps=upper(title)
    if label=="ETKİNLİK" and caps=="ODUNPAZARI’NDA ÜCRETSİZ KONSER":
        predetermined=("ODUNPAZARI’NDA","ÜCRETSİZ","KONSER")
    else:
        predetermined=None
    def wrap(txt,f):
        lines=[]
        line=""
        for word in txt.split():
            proposal=(line+" "+word).strip()
            if line and d.textlength(proposal,font=f)*condensed>942:
                lines.append(line)
                line=word
            else:
                line=proposal
        return lines+[line]
    size=139
    while size>=54:
        f=font(size)
        lines=predetermined or wrap(caps,f)
        if 1<=len(lines)<=4 and all(d.textlength(x,font=f)*condensed<=943 for x in lines) and len(lines)*(size+15)<=588:
            break
        size-=2
    else:
        raise ValueError("Başlık haber kartına sığmadı")
    def line_draw(line,y,color):
        bbox=f.getbbox(line)
        pad=8
        img=Image.new("RGBA",(bbox[2]-bbox[0]+2*pad,bbox[3]-bbox[1]+2*pad),(0,0,0,0))
        ImageDraw.Draw(img).text((pad-bbox[0],pad-bbox[1]),line,font=f,fill=color)
        img=img.resize((round(img.width*condensed),img.height),Image.Resampling.LANCZOS)
        canvas.paste(img,(62,y),img)
    y=398 if label=="ÖRNEK" else 365
    for idx,line in enumerate(lines):
        color=red if (idx==len(lines)-1 and len(lines)>1) or (label=="ETKİNLİK" and line=="ÜCRETSİZ") else white
        line_draw(line,y,color)
        y+=size+15
    separator=min(997,max(812,y+34))
    d.rectangle((0,separator,1080,1350),fill="#101C2A")
    d.line((69,separator,1011,separator),fill="#33465D",width=3)
    if detail:
        put(69,separator+33,detail,font(40))
        put(69,separator+108,time_text,font(43),white)
    else:
        put(69,separator+51,time_text,font(49),white)
    put(69,1231,"KAYNAK",font(20),red)
    put(178,1225,source,font(30),muted)
    canvas.save(path,format="JPEG",quality=94,optimize=True)
    with Image.open(path) as check:
        assert check.size==(1080,1350) and not check.getexif()
        check.verify()
