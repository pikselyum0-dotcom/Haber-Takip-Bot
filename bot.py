#!/usr/bin/env python3
"""Conservative, deterministic local news editorial pipeline."""
import argparse
import datetime as dt
from email.utils import parsedate_to_datetime
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import wave
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
TZ = ZoneInfo("Europe/Istanbul")
ESTRAM = "https://estram.com.tr/"
ESKI = "https://www.eskisehir-eski.gov.tr/basin/su-kesintileri"
DISTRICTS = "Alpu Beylikova Çifteler Günyüzü Han İnönü Mahmudiye Mihalgazi Mihalıççık Odunpazarı Sarıcakaya Seyitgazi Sivrihisar Tepebaşı".split()
LIMIT = 5
MAX_AGE = dt.timedelta(hours=36)
MAX_BODY = 1_200_000

def fold(s):
    return s.translate(str.maketrans("Iİ", "ıi")).lower()

def clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", s or "")).split())

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def fetch(url):
    if urlsplit(url).scheme != "https":
        raise ValueError("HTTPS şart")
    req = Request(url, headers={"User-Agent":"EskisehirGundem/1.0 (hourly public RSS; no media)"})
    with build_opener(NoRedirect).open(req, timeout=10) as response:
        result = response.read(MAX_BODY + 1)
    if len(result) > MAX_BODY or re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", result[:4096], re.I) and b"<?xml" in result[:200]:
        raise ValueError("Akış boyutu ya da XML türü")
    return result

def rss_source(src, raw, now):
    if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", raw, re.I):
        raise ValueError("DTD desteklenmiyor")
    root = ET.fromstring(raw)
    items = []
    for i in root.findall("./channel/item")[:60]:
        title = clean(i.findtext("title"))
        url = urlsplit(clean(i.findtext("link")))
        allowed = urlsplit(src["url"]).hostname.removeprefix("www.")
        if url.scheme != "https" or not url.hostname or url.hostname.removeprefix("www.") != allowed or url.username or url.password or url.port not in (None, 443):
            continue
        try:
            when = parsedate_to_datetime(i.findtext("pubDate"))
            if when.tzinfo is None or not dt.timedelta(minutes=-10) <= now - when <= MAX_AGE:
                continue
        except (ValueError, TypeError, OverflowError):
            continue
        if title:
            items.append({"title":title[:220], "url":urlunsplit(("https",url.hostname,url.path,"","")), "source":src["name"], "official":src["official"]})
    return items

class ESKIParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open = None
        self.tag = None
        self.title = None
        self.parts = []
        self.notes = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "h2" and "no-margin-top" in attrs.get("class","").split():
            self.tag, self.parts, self.title = "h2", [], None
        elif tag == "p" and self.title:
            self.tag, self.parts = "p", []
        elif tag == "div" and self.title:
            self.title = None

    def handle_data(self, data):
        if self.tag:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag != self.tag:
            return
        s = " ".join("".join(self.parts).split())
        if tag == "h2":
            self.title = s
        if tag == "p":
            self.notes.append((self.title,s))
            self.title = None
        self.tag = None

DATE_HOUR = re.compile(r"(?P<date>\d{2}\.\d{2}\.\d{4})\s+tarihinde\s+saat\s+(?P<hour>\d{2}[:.]\d{2})")
MONTHS = "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık".split()

def matched_times(s):
    for m in DATE_HOUR.finditer(s):
        try:
            stamp = dt.datetime.strptime(f"{m['date']} {m['hour'].replace('.',':')}", "%d.%m.%Y %H:%M").replace(tzinfo=TZ)
        except ValueError:
            continue
        yield m, stamp

def eski_items(raw, now):
    p = ESKIParser()
    p.feed(raw.decode("utf-8","strict"))
    events = []
    for title, body in p.notes:
        district = next((d for d in DISTRICTS if title.startswith(d+" İlçesi ")),None)
        if not district:
            continue
        neighborhood = title.removeprefix(district+" İlçesi ").split(" Mahallesi",1)
        if len(neighborhood) != 2 or not re.fullmatch(r"[A-Za-zÇĞİÖŞÜçğıöşü0-9][A-Za-zÇĞİÖŞÜçğıöşü0-9 -]{1,45}", neighborhood[0]):
            continue
        loc = neighborhood[0]
        s = fold(body)
        timestamps = list(matched_times(s))
        if not timestamps or "su kesintisi" not in s or "mahallenin bir kısmında" not in s:
            continue
        m, start = timestamps[0]
        tail = s[m.end():m.end()+90]
        if not any(k in tail for k in ("su kesintisi yapılmıştır","su kesintisi yapılacaktır")):
            continue
        restoration = None
        if len(timestamps) == 2:
            m2, end = timestamps[1]
            if any(k in s[m2.end():m2.end()+110] for k in ("su verilmeye başlanmıştır","su verilmeye başlanılmiştir")) and start < end <= now:
                restoration = end
            else:
                continue
        elif len(timestamps) > 2:
            continue
        if restoration:
            status = "restored"
        elif "yapılacaktır" in tail and now < start <= now + dt.timedelta(hours=24):
            status = "planned"
        elif "yapılmıştır" in tail and start <= now and now - start < dt.timedelta(hours=4) and not re.search(r"giderilmiş|su veril|tamamlan", s):
            status = "active"
        else:
            continue
        if not -dt.timedelta(hours=24) <= now-start <= MAX_AGE:
            continue
        title = f"{district} {loc} su kesintisi"
        key = hashlib.sha256(f"water|{district}|{loc}|{start.isoformat()}".encode()).hexdigest()[:24]
        events.append({"id": key,"timestamp":start.isoformat(),"status":status,"district":district,"neighborhood":loc,
                       "restored":restoration.isoformat() if restoration else None,"headline":title,"sources":[{"name":"ESKİ","url":ESKI}]})
    return events

def estram_items(raw, now):
    # ESTRAM homepage official "Duyurular" carousel; require exact notice shape.
    content=raw.decode("utf-8","strict")
    if 'class="testimonial-content testimonials-carousel' not in content:
        return []
    block=content.split('class="testimonial-content testimonials-carousel',1)[1].split("<!-- End Testimonials",1)[0]
    events={}
    for m in re.finditer(r'<h5[^>]*>[^<]{1,100}</h5>\s*(\d{2}\.\d{2}\.\d{4})\s*<br\s*/?>\s*<span>([^<]{1,400})</span>',block,re.I):
        statement=fold(clean(m[2])).replace("’","'")
        if not re.search(r"bakım onarım faaliyetleri nedeniyle gece tramvay seferleri yapılamayacaktır[.!]?$",statement):
            continue
        d=re.match(r"^(\d{1,2})\s+([a-zçğıöşü]+)\s+(\d{4})\b",statement)
        if not d:
            continue
        try:
            month=[fold(x) for x in MONTHS].index(d[2])+1
            day=dt.date(int(d[3]),month,int(d[1]))
            posted=dt.datetime.strptime(m[1],"%d.%m.%Y").date()
        except ValueError:
            continue
        if not 0 <= (now.date()-posted).days <= 3 or not now.date() <= day <= now.date()+dt.timedelta(days=3):
            continue
        # Present only the date the operator indicated; no predicted start/end time.
        stamp=dt.datetime.combine(day,dt.time(0),TZ).isoformat()
        key=hashlib.sha256(f"tram-night|{stamp}".encode()).hexdigest()[:24]
        events[key]={"id":key,"timestamp":stamp,"category":"tram","status":"planned",
                    "headline":"Eskişehir’de gece tramvayı için sefer duyurusu",
                    "sources":[{"name":"ESTRAM","url":ESTRAM}]}
    return list(events.values())

def load_state(path):
    if not path.exists():
        return {"days":{},"events":{}}
    data = json.loads(path.read_text())
    if not isinstance(data.get("days"), dict) or not isinstance(data.get("events"), dict):
        raise ValueError("Haber takip kaydı bozuk; tekrarı önlemek için duruldu.")
    return data

def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".next")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n")
    tmp.replace(path)

def select(args, now): 
    state = load_state(args.state)
    feeds = json.loads((BASE/"sources.json").read_text())
    coverage = {}
    for src in feeds:
        try:
            count = len(rss_source(src,fetch(src["url"]),now))
            coverage[src["name"]] = {"durum":"ok", "güncel_aday":count,"video":"yapısal doğrulama yok; üretime alınmadı"}
        except Exception as e:
            coverage[src["name"]] = {"durum":"erişilemedi", "neden":type(e).__name__}
    try:
        events = eski_items(fetch(ESKI),now)
    except Exception as e:
        print("ESKİ doğrulaması durdu:", type(e).__name__)
        events = []
        coverage["ESKİ"] = {"durum":"erişilemedi","neden":type(e).__name__}
    else:
        coverage["ESKİ"] = {"durum":"ok","güncel_aday":len(events)}
    try:
        transport=estram_items(fetch(ESTRAM),now)
        coverage["ESTRAM"]={"durum":"ok","güncel_aday":len(transport)}
        events.extend(transport)
    except Exception as e:
        coverage["ESTRAM"]={"durum":"erişilemedi","neden":type(e).__name__}
    day = now.date().isoformat()
    slots = max(0,LIMIT-state["days"].get(day,0))
    fresh = [event for event in sorted(events,key=lambda x:(x["status"]!="restored",x["timestamp"]),reverse=True)
             if event["id"] not in state["events"] and (event["status"]!="restored" or args.live_test
                 or now-dt.datetime.fromisoformat(event["restored"])<=dt.timedelta(hours=3))]
    if args.live_test:
        fresh = fresh[:1]
        for x in fresh:
            x["review_test"] = True
    else:
        fresh = fresh[:min(1,slots)]
    save_json(args.queue,{"day":day,"events":fresh,"source_health":coverage})
    print(json.dumps({"adet":len(fresh),"sağlık":coverage},ensure_ascii=False))

def spoken(stamp):
    when = dt.datetime.fromisoformat(stamp)
    return f"{when.day} {MONTHS[when.month-1]}, saat {when.hour:02d}:{when.minute:02d}"

def script(event):
    if event.get("demo"):
        return ["Bu bir deneme videosu. Gerçek bir haber değil.",
                "Eskişehir haber botu, ses ve altyazı sistemini test ediyor.",
                "Normal çalışmada yalnızca doğrulanabilen bilgiler kullanılır.",
                "Bu örnekte gördüğünüz çizimler özgün ve temsilî.",
                "Videolar, sosyal medyaya değil, önce editörün kontrolüne gider."]
    if event.get("category")=="tram":
        day=dt.datetime.fromisoformat(event["timestamp"])
        date=f"{day.day} {MONTHS[day.month-1]}"
        return ["Gece tramvayını kullanacak Eskişehirliler için bir ulaşım duyurusu var.",
                f"ESTRAM, {date} tarihli gece seferlerinin yapılmayacağını açıkladı.",
                "Duyuruda gerekçe olarak bakım ve onarım çalışmaları gösterildi.",
                "Yola çıkmadan önce güncel sefer bilgilerine ESTRAM'ın sitesinden bakabilirsiniz.",
                "Resmî duyuru bağlantısı açıklamada."]
    district, loc = event["district"], event["neighborhood"]
    time = spoken(event["timestamp"])
    if event["status"] == "restored":
        lead = f"{district}, {loc} Mahallesi'nde su yeniden veriliyor."
        timing = f"ESKİ'ye göre kesinti {time} civarında başladı."
        step = f"Su, {spoken(event['restored'])} itibarıyla yeniden verilmeye başlandı."
    elif event["status"] == "planned":
        lead = f"{district}, {loc} Mahallesi için su kesintisi duyuruldu."
        timing = f"ESKİ'nin açıkladığı başlangıç: {time}."
        step = "Yeni bir bilgi için ESKİ'nin su kesintisi sayfasını takip edebilirsiniz."
    else:
        lead = f"{district}, {loc} Mahallesi'nin bir bölümünde su kesintisi oldu."
        timing = f"ESKİ, kesintinin {time} civarında başladığını bildirdi."
        step = "Güncel durumu ESKİ'nin su kesintisi sayfasından kontrol edebilirsiniz."
    return [lead, timing, "Duyuru, mahallenin tamamını değil, bir bölümünü kapsıyor.", step, "Kaynak bağlantısı açıklamada."]

def run(cmd, **kwargs):
    return subprocess.run(cmd,check=True,timeout=180,**kwargs)

def render(args,event):
    from video import make_video
    artifact = args.out/event["id"]
    artifact.mkdir(parents=True,exist_ok=True)
    lines = script(event)
    make_video(event, lines, artifact, args.model)
    disclaimer = "DENEME – GERÇEK HABER DEĞİL" if event.get("demo") else "İnceleme taslağı; yayımlamadan önce kaynak güncelliğini kontrol et."
    hashtags = [] if event.get("demo") else (["Eskişehir","ESTRAM","Tramvay"] if event.get("category")=="tram" else ["Eskişehir",event["district"],"SuKesintisi"])
    meta = {"başlık":event["headline"],"açıklama":" ".join(lines[:3]),"metin":" ".join(lines),
            "kaynaklar":event["sources"],"etiketler":hashtags,"not":disclaimer,
            "görseller":"Yerel olarak çizilmiş temsilî grafikler; üçüncü taraf medya yok.","ses":"Piper Antalia (Patientdesk.ai), CC BY 4.0; sentetik ses. https://huggingface.co/ozgurguler/piper-tr-antalia-medium", 
            "taslak":True}
    save_json(artifact/"haber.json", meta)
    (artifact/"aciklama.txt").write_text(event["headline"]+"\n\n"+meta["açıklama"]+"\n\n"+"\n".join(s["name"]+": "+s["url"] for s in meta["kaynaklar"])+"\n"+" ".join("#"+x for x in hashtags)+"\n\n"+disclaimer+"\nSentetik ses: Antalia (Patientdesk.ai), CC BY 4.0. https://huggingface.co/ozgurguler/piper-tr-antalia-medium\n")

def render_queue(args,now):
    q = json.loads(args.queue.read_text())
    state = load_state(args.state)
    day = now.date().isoformat()
    if q["day"] != day:
        raise ValueError("Kuyruğun tarihi değişti; yeni tarama gerekli.")
    for event in q["events"]:
        test = event.get("demo") or event.get("review_test")
        if not test and (state["days"].get(day,0)>=LIMIT or event["id"] in state["events"]):
            continue
        render(args,event)
        if not test:
            state["days"][day] = state["days"].get(day,0)+1
            state["events"][event["id"]] = day
            oldest=(now.date()-dt.timedelta(days=30)).isoformat()
            state["events"]={k:v for k,v in state["events"].items() if v>=oldest}
            state["days"]={k:v for k,v in state["days"].items() if k>=oldest}
            save_json(args.state,state)
        print("Video ve teslim dosyaları doğrulandı:", event["id"])

def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode", choices=["scan","render","demo"])
    p.add_argument("--state",type=Path,default=Path("bot_state.json"))
    p.add_argument("--queue",type=Path,default=Path("queue.json"))
    p.add_argument("--out",type=Path,default=Path("output"))
    p.add_argument("--model",type=Path)
    p.add_argument("--live-test",action="store_true")
    args=p.parse_args()
    now=dt.datetime.now(TZ)
    if args.mode=="scan":
        select(args,now)
    elif args.mode=="render":
        render_queue(args,now)
    else:
        render(args,{"id":"demo","demo":True,"headline":"Haber botu nasıl çalışıyor?","sources":[]})

if __name__=="__main__":
    main()
