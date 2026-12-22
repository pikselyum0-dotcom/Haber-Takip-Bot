#!/usr/bin/env python3
"""Conservative, deterministic local news editorial pipeline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
from email.utils import parsedate_to_datetime
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
TZ = ZoneInfo("Europe/Istanbul")
ESTRAM = "https://estram.com.tr/"
ESKI = "https://www.eskisehir-eski.gov.tr/basin/su-kesintileri"
VALILIK = "https://www.eskisehir.gov.tr/duyurular"
OD_ORIGIN = "https://www.odunpazari.bel.tr"
OD_INDEXES = (OD_ORIGIN+"/guncel/haberler", OD_ORIGIN+"/guncel/duyurular")
VENUES = ("Hasan Polatkan Kültür Merkezi", "Yunus Emre Kültür ve Sanat Merkezi")
WEEKDAYS = ("pazartesi","salı","çarşamba","perşembe","cuma","cumartesi","pazar")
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

class ListingAnchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=="a":
            self.links.append(dict(attrs))

def od_event_paths(raw):
    anchors=ListingAnchors()
    anchors.feed(raw.decode("utf-8","strict"))
    found={}
    for a in anchors.links:
        href=a.get("href","")
        if "news-list-image" not in a.get("class","").split():
            continue
        if re.fullmatch(r"/guncel/(?:haberler/genel-haberler|duyurular)/[a-z0-9-]{4,160}",href) and any(hint in href for hint in ("konser","turku","koro","senfoni")):
            found[href]=True
    return list(found)

def valilik_candidates(raw):
    anchors=ListingAnchors()
    anchors.feed(raw.decode("utf-8","strict"))
    return len({a.get("href","") for a in anchors.links
                if re.fullmatch(r"/[a-z0-9-]{10,120}",a.get("href","")) and any(x in a["href"] for x in ("duyuru","ilan","aciklama","tedbir"))})

def od_event(raw,url,now):
    if not re.fullmatch(re.escape(OD_ORIGIN)+r"/guncel/(?:haberler/genel-haberler|duyurular)/[a-z0-9-]{4,160}",url):
        return None
    doc=raw.decode("utf-8","strict")
    segment=re.search(r'<div class="[^"]*\bmain-txt\b[^"]*"[^>]*>\s*<br\s*/?>\s*<small>(.*?)</small>\s*<div class="engCev"[^>]*>(.*?)</div>',doc,re.S)
    if not segment:
        return None
    months=[fold(x) for x in MONTHS]
    published=re.fullmatch(r"(\d{1,2}) ("+"|".join(months)+r") (\d{4})(?: ([a-zçğıöşü]+))?",fold(clean(segment[1])))
    if not published:
        return None
    try:
        posted=dt.date(int(published[3]),months.index(published[2])+1,int(published[1]))
    except ValueError:
        return None
    if not 0<=(now.date()-posted).days<=14 or (published[4] and published[4]!=WEEKDAYS[posted.weekday()]):
        return None
    body=fold(clean(segment[2])).replace("’","'")
    if re.search(r"iptal|ertelen|ücretsiz değil|ücretsiz olmay|sonraki bir tarihe",body):
        return None
    dates="|".join(months)
    days="|".join(WEEKDAYS)
    valid={}
    for venue in VENUES:
        pattern=(rf"(?<![\w.])(\d{{1,2}}) ({dates})(?: (\d{{4}}))? ({days}) günü saat (\d{{1,2}})[.:](\d{{2}})"
                 rf"'(?:de|da|te|ta) {re.escape(fold(venue))}'(?:nde|nda) düzenlenecek konser ücretsiz olarak gerçekleştirilecek\b")
        for m in re.finditer(pattern,body):
            for year in [int(m[3])] if m[3] else [posted.year,posted.year+1]:
                try:
                    stamp=dt.datetime(year,months.index(m[2])+1,int(m[1]),int(m[5]),int(m[6]),tzinfo=TZ)
                except ValueError:
                    continue
                if WEEKDAYS[stamp.weekday()]==m[4] and posted<=stamp.date() and dt.timedelta(0)<stamp-now<=dt.timedelta(days=3):
                    valid[(stamp,venue)]=True
    if len(valid)!=1:
        return None
    stamp,venue=next(iter(valid))
    category="ege" if "ege türküleri" in body else "konser"
    headline="Odunpazarı’nda ücretsiz konser"
    key=hashlib.sha256(f"od-concert|{stamp.isoformat()}|{venue}".encode()).hexdigest()[:24]
    return {"id":key,"timestamp":stamp.isoformat(),"category":"concert","status":"planned","theme":category,
            "venue":venue,"headline":headline,"sources":[{"name":"Odunpazarı Belediyesi","url":url}]}

def fetch_result(url):
    try:
        return fetch(url),None
    except Exception as e:
        return None,type(e).__name__

def check_odunpazari(now):
    coverage={}
    paths=[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for url,(raw,reason) in zip(OD_INDEXES,pool.map(fetch_result,OD_INDEXES)):
            name="Odunpazarı Belediyesi "+("haberler" if url.endswith("haberler") else "duyurular")
            if raw:
                try:
                    candidates=od_event_paths(raw)
                except (UnicodeError,ValueError):
                    coverage[name]={"durum":"ayrıştırılamadı"}
                    continue
                paths.extend(candidates)
                coverage[name]={"durum":"ok","konser_adayı":len(candidates)}
            else:
                coverage[name]={"durum":"erişilemedi","neden":reason}
    urls=[OD_ORIGIN+p for p in list(dict.fromkeys(paths))[:4]]
    found={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for url,(raw,reason) in zip(urls,pool.map(fetch_result,urls)):
            if raw:
                try:
                    event=od_event(raw,url,now)
                except (UnicodeError,ValueError):
                    continue
                if event:
                    found[event["id"]]=event
    return list(found.values()),coverage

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
            coverage[src["name"]] = {"durum":"ok", "güncel_aday":count,"taslak":"yapısal doğrulama yok; üretime alınmadı"}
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
    with ThreadPoolExecutor(max_workers=2) as pool:
        val_future=pool.submit(fetch_result,VALILIK)
        od_future=pool.submit(check_odunpazari,now)
        raw,reason=val_future.result()
        if raw:
            try:
                coverage["Eskişehir Valiliği"]={"durum":"ok","duyuru_adayı":valilik_candidates(raw),"taslak":"otomatik üretime alınmadı"}
            except (UnicodeError,ValueError):
                coverage["Eskişehir Valiliği"]={"durum":"ayrıştırılamadı"}
        else:
            coverage["Eskişehir Valiliği"]={"durum":"erişilemedi","neden":reason}
        od_events,od_coverage=od_future.result()
        events.extend(od_events)
        coverage.update(od_coverage)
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

def display_date(stamp):
    when = dt.datetime.fromisoformat(stamp)
    return f"{when.day} {MONTHS[when.month-1]} saat {when:%H:%M}"

def script(event):
    if event.get("demo"):
        return ["Kurgusal deneme. Gerçek haber veya fotoğraf değildir."]
    if event.get("category")=="concert":
        stamp=dt.datetime.fromisoformat(event["timestamp"])
        prefix="Ege türküleri Eskişehir’de. " if event.get("theme")=="ege" else ""
        return [prefix+f"Odunpazarı Belediyesi’nin ücretsiz konseri, {stamp.day} {MONTHS[stamp.month-1]} {WEEKDAYS[stamp.weekday()].capitalize()} saat {stamp:%H.%M}’de {event['venue']}’nde."]
    if event.get("category")=="tram":
        day=dt.datetime.fromisoformat(event["timestamp"])
        return [f"ESTRAM, bakım ve onarım çalışması nedeniyle {day.day} {MONTHS[day.month-1]} tarihli gece tramvay seferlerinin yapılmayacağını duyurdu."]
    district, loc = event["district"], event["neighborhood"]
    time=display_date(event["timestamp"])
    if event["status"]=="restored":
        end=dt.datetime.fromisoformat(event["restored"])
        end_label=f"{end:%H:%M}" if end.date()==dt.datetime.fromisoformat(event["timestamp"]).date() else display_date(event["restored"])
        return [f"{district} ilçesinin {loc} Mahallesi’nde su kesintisi yaşandı.",
                f"ESKİ’ye göre {time} civarında başlayan kesintinin ardından {end_label} itibarıyla mahalleye yeniden su verildi."]
    if event["status"]=="planned":
        return [f"ESKİ, {district} ilçesinin {loc} Mahallesi’nin bir bölümünde {time} itibarıyla su kesintisi planlandığını duyurdu."]
    return [f"ESKİ’ye göre {district} ilçesinin {loc} Mahallesi’nin bir bölümünde {time} civarında su kesintisi başladı."]

def editorial_label(event,now):
    if event.get("demo"):
        return "ÖRNEK"
    stamp=dt.datetime.fromisoformat(event["timestamp"])
    sources=event.get("sources",[])
    urls=[source.get("url") for source in sources]
    if event.get("category")=="concert":
        if (any(u.startswith(OD_ORIGIN+"/guncel/") for u in urls if isinstance(u,str)) and
                event.get("venue") in VENUES and dt.timedelta(0)<stamp-now<=dt.timedelta(days=3)):
            return "ETKİNLİK"
        return None
    if event.get("category")=="tram":
        if ESTRAM in urls and event["status"]=="planned" and now.date()<=stamp.date()<=now.date()+dt.timedelta(days=3):
            return "DUYURU"
        return None
    if ESKI not in urls or event.get("district") not in DISTRICTS or not event.get("neighborhood"):
        return None
    age=now-stamp
    if event["status"]=="active" and dt.timedelta(0)<=age<=dt.timedelta(hours=4):
        return "SON DAKİKA" if age<=dt.timedelta(minutes=90) else "GÜNDEM"
    if event["status"]=="planned" and dt.timedelta(0)<=stamp-now<=dt.timedelta(hours=24):
        return "DUYURU"
    if event["status"]=="restored" and event.get("restored"):
        end=dt.datetime.fromisoformat(event["restored"])
        if dt.timedelta(0)<=now-end<=dt.timedelta(hours=3) and end-stamp>=dt.timedelta(minutes=30):
            return "GÜNDEM"
    return None

def render(args,event,now=None):
    from photo_post import prepare, make_editorial_card
    artifact = args.out/event["id"]
    artifact.mkdir(parents=True,exist_ok=True)
    for stale in [*artifact.glob("foto-*.jpg"), artifact/"haber-karti.jpg"]:
        stale.unlink(missing_ok=True)
    photos=prepare(event,artifact,args.photo_catalog)
    hashtags = ["Eskişehir","Odunpazarı"] if event.get("category")=="concert" else [] if event.get("demo") else (["Eskişehir","ESTRAM","Tramvay"] if event.get("category")=="tram" else ["Eskişehir",event["district"],"SuKesintisi"])
    lines=script(event)
    title=event["headline"]
    if event.get("category")=="concert":
        title="Odunpazarı’nda ücretsiz konser"
    elif event.get("status")=="restored":
        title=f"{event['neighborhood']} Mahallesi’ne yeniden su verildi"
    elif event.get("status")=="active" and event.get("category")!="tram":
        title=f"{event['neighborhood']} Mahallesi’nde su kesintisi"
    elif event.get("status")=="planned" and event.get("category")=="tram":
        title="Gece tramvayı seferleri iptal"
    elif event.get("status")=="planned":
        title=f"{event['neighborhood']} Mahallesi’nde planlı su kesintisi"
    label=editorial_label(event,now or dt.datetime.now(TZ)) if not photos else None
    card=None
    if label:
        source="Kurgusal deneme" if event.get("demo") else event["sources"][0]["name"]
        if event.get("demo"):
            event_time="Gerçek haber değildir"
        elif event.get("category")=="concert":
            stamp=dt.datetime.fromisoformat(event["timestamp"])
            event_time=f"{stamp.day} {MONTHS[stamp.month-1]} {stamp.year} · {stamp:%H.%M}"
        elif event.get("category")=="tram":
            stamp=dt.datetime.fromisoformat(event["timestamp"])
            event_time=f"{stamp.day} {MONTHS[stamp.month-1]} {stamp.year} · Sefer tarihi"
        else:
            stamp=dt.datetime.fromisoformat(event["restored"] if event.get("status")=="restored" else event["timestamp"])
            event_time=f"{stamp.day} {MONTHS[stamp.month-1]} {stamp.year} · {stamp:%H:%M}"
        path=artifact/"haber-karti.jpg"
        make_editorial_card(path,title,label,source,event_time,detail=event.get("venue"))
        card={"filename":path.name,"etiket":label,"kaynak":source,"olay_zamanı":event_time,"tür":"özgün tipografik haber kartı; fotoğraf yok"}
    if event.get("demo"):
        disclaimer="Kurgusal demo, gerçek haber değil."
    elif card:
        disclaimer="Haber kartı fotoğraf içermez. Özel inceleme taslağı."
    elif photos:
        disclaimer="Özel inceleme taslağı. Yayımlamadan önce güncelliğini ve fotoğraf atıflarını kontrol et."
    else:
        disclaimer="Yalnız metin: Haber kartı ölçütleri karşılanmadı, yeniden kullanım izni doğrulanmış olay fotoğrafı yok."
    credits=[f"Fotoğraf {i}: {x['author']} / {x['license']} · {x['url']} · {x['license_url']} · {x['changes']}" for i,x in enumerate(photos,1)]
    meta={"başlık":title,"açıklama":" ".join(lines),"kaynaklar":event["sources"],"etiketler":hashtags,"not":disclaimer,
          "görseller":photos,"kart":card,"biçim":("kaydırmalı" if len(photos)>1 else "tek fotoğraf" if photos else "haber kartı" if card else "yalnız metin"),
          "taslak":True,"otomatik_yayın":False}
    save_json(artifact/"haber.json",meta)
    (artifact/"aciklama.txt").write_text(title+"\n\n"+meta["açıklama"]+"\n\n"+"\n".join(s["name"]+": "+s["url"] for s in meta["kaynaklar"])+
        "\n"+" ".join("#"+x for x in hashtags)+"\n"+("\n".join(credits)+"\n" if credits else "")+"\n"+disclaimer+"\n")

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
        render(args,event,now)
        if not test:
            state["days"][day] = state["days"].get(day,0)+1
            state["events"][event["id"]] = day
            oldest=(now.date()-dt.timedelta(days=30)).isoformat()
            state["events"]={k:v for k,v in state["events"].items() if v>=oldest}
            state["days"]={k:v for k,v in state["days"].items() if k>=oldest}
            save_json(args.state,state)
        print("İnceleme dosyaları doğrulandı:", event["id"])

def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode", choices=["scan","render","demo"])
    p.add_argument("--state",type=Path,default=Path("bot_state.json"))
    p.add_argument("--queue",type=Path,default=Path("queue.json"))
    p.add_argument("--out",type=Path,default=Path("output"))
    p.add_argument("--photo-catalog",type=Path,default=BASE/"photo_manifest.json")
    p.add_argument("--live-test",action="store_true")
    args=p.parse_args()
    now=dt.datetime.now(TZ)
    if args.mode=="scan":
        select(args,now)
    elif args.mode=="render":
        render_queue(args,now)
    else:
        render(args,{"id":"demo","demo":True,"headline":"Eskişehir haber postu: örnek taslak","sources":[]})

if __name__=="__main__":
    main()
