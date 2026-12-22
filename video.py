"""Offline Piper sentence-level captions and original graphic cards."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import wave
from PIL import Image, ImageDraw, ImageFont

W,H=1080,1920
FONTDIR=Path("/usr/share/fonts/truetype/dejavu")

def call(args):
    return subprocess.run(args,check=True,capture_output=True,timeout=160)

def font(n,bold=False):
    return ImageFont.truetype(str(FONTDIR/("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")),n)

def wrap(draw,text,f,w):
    lines=[]
    part=""
    for word in text.split():
        nxt=(part+" "+word).strip()
        if part and draw.textlength(nxt,font=f)>w:
            lines.append(part)
            part=word
        else:
            part=nxt
    return lines+[part] if part else lines

def multiline(draw, text, x, y, width, size, color, *, bold=False, maxlines=4):
    f=font(size,bold)
    lines=wrap(draw,text,f,width)
    while len(lines)>maxlines or any(draw.textlength(l,font=f)>width for l in lines):
        size-=2
        if size<20:
            raise ValueError("ekran yazısı sığmadı")
        f=font(size,bold)
        lines=wrap(draw,text,f,width)
    for ln in lines:
        draw.text((x,y),ln,font=f,fill=color,anchor="lt")
        y+=size+13
    return y

def card(event, line, index, total, target):
    image=Image.new("RGB",(W,H),"#102333")
    d=ImageDraw.Draw(image)
    palette=["#65E1CE","#91C5FF","#FACC77","#65E1CE","#91C5FF"]
    spark=palette[index%len(palette)]
    d.rectangle((0,0,W,24),fill=spark)
    for offset in range(-900,1800,150):
        d.line((offset,840,offset+850,0), fill="#173143", width=2)
    d.rounded_rectangle((74,146,765,220),37,fill="#1A3D4F")
    d.text((108,163),"ESKİŞEHİR  /  YEREL GÜNDEM",font=font(33,True),fill="#BEE3F2",anchor="lt")
    is_demo=event.get("demo")
    is_test=event.get("review_test")
    d.text((76,288), "DENEME · GERÇEK HABER DEĞİL" if is_demo else "İNCELEME TASLAĞI",
           font=font(35,True),fill=spark,anchor="lt")
    if is_demo:
        head=event["headline"]
    elif event.get("category")=="tram":
        head=event["headline"]
    elif event["status"]=="restored":
        head=f"{event['neighborhood']} Mahallesi'ne su yeniden veriliyor"
    elif event["status"]=="active":
        head=f"{event['neighborhood']} Mahallesi'nde su kesintisi"
    else:
        head=f"{event['neighborhood']} Mahallesi'nde planlı su kesintisi"
    multiline(d,head,76,376,928,72,"#F4F7FA",bold=True,maxlines=4)
    cy=970
    d.ellipse((358,cy-180,720,cy+180),fill="#153B53",outline="#2B6077",width=3)
    for ri in range(index+1):
        r=120+ri*30
        d.arc((540-r,cy-r,540+r,cy+r),20+ri*16,162+ri*14,fill=spark,width=3)
    # Original water-drop icon, no sourced imagery.
    if event.get("category")=="tram":
        d.rounded_rectangle((465,cy-96,615,cy+59),22,fill=spark)
        d.rounded_rectangle((482,cy-70,598,cy-7),10,fill="#153B53")
        d.line((500,cy+58,473,cy+98),fill=spark,width=10)
        d.line((580,cy+58,607,cy+98),fill=spark,width=10)
        d.line((490,cy+82,591,cy+82),fill=spark,width=8)
    else:
        d.polygon([(540,cy-116),(455,cy+8),(469,cy+70),(510,cy+104),(571,cy+104),(611,cy+70),(624,cy+8)],fill=spark)
        d.arc((480,cy-15,602,cy+84),18,145,fill="#E3F7F6",width=8)
    d.rounded_rectangle((74,1190,1006,1560),34,fill="#0B1A25",outline="#234354",width=3)
    d.text((117,1244),f"{index+1:02d} / {total:02d}",font=font(32,True),fill=spark,anchor="lt")
    multiline(d,line,117,1312,845,47,"#FFFFFF",bold=True,maxlines=4)
    d.rounded_rectangle((78,1623,998,1640),8,fill="#345063")
    d.rounded_rectangle((78,1623,78+int(920*(index+1)/total),1640),8,fill=spark)
    caption = "Test · Kurgusal demo" if is_demo else "Kaynak: "+event["sources"][0]["name"]+" · Temsilî grafik"
    d.text((78,1679),caption,font=font(32),fill="#C3D4DF",anchor="lt")
    d.text((78,1741),"Sentetik Türkçe ses · Taslak",font=font(28),fill="#95B1C3",anchor="lt")
    image.save(target,optimize=False)

def srtstamp(n):
    ms=round(n*1000)
    return f"{ms//3600000:02d}:{(ms//60000)%60:02d}:{(ms//1000)%60:02d},{ms%1000:03d}"

NUMS="sıfır bir iki üç dört beş altı yedi sekiz dokuz".split()
TENS="_ on yirmi otuz kırk elli altmış yetmiş seksen doksan".split()

def trnumber(n):
    if n<10: return NUMS[n]
    if n<100: return TENS[n//10]+(" "+NUMS[n%10] if n%10 else "")
    if n<1000: return ("yüz" if n<200 else NUMS[n//100]+" yüz")+(" "+trnumber(n%100) if n%100 else "")
    if n<10000: return ("bin" if n<2000 else NUMS[n//1000]+" bin")+(" "+trnumber(n%1000) if n%1000 else "")
    return str(n)

def make_video(event, lines, artifact, model):
    if not model or not model.is_file():
        raise ValueError("Doğrulanmış Piper ses modeli bulunamadı")
    with tempfile.TemporaryDirectory(prefix="news-render-") as folder:
        tmp=Path(folder)
        samples=[]
        rate=22050
        for i,line in enumerate(lines):
            path=tmp/f"v{i}.wav"
            import re
            spoken=re.sub(r"(\d\d):(\d\d)",lambda m:trnumber(int(m[1]))+(" "+trnumber(int(m[2])) if int(m[2]) else ""),line)
            spoken=re.sub(r"\b\d{1,4}\b",lambda m:trnumber(int(m[0])),spoken)
            subprocess.run([str(Path(sys.executable).parent/"piper"),"--model",str(model),"--output_file",str(path)],input=spoken+"\n",text=True,check=True,capture_output=True,timeout=40)
            with wave.open(str(path),"rb") as w:
                if w.getnchannels()!=1 or w.getsampwidth()!=2:
                    raise ValueError("Piper ses biçimi beklenmedik")
                rate=w.getframerate()
                sample=w.readframes(w.getnframes())
            if len(sample)<rate:
                raise ValueError("Piper ses üretmedi")
            samples.append(sample)
        total=sum(len(s) for s in samples)/(rate*2)
        if total>38:
            raise ValueError("Haber 40 saniye sınırını aşıyor")
        gap=max(.30,(20.65-total)/len(lines))
        if gap>1.7:
            raise ValueError("Metin 20 saniyelik video için yetersiz")
        pause=bytes(2*round(gap*rate))
        lengths=[(len(s)+len(pause))/(rate*2) for s in samples]
        seconds=sum(lengths)
        if not 20.0<=seconds<=39.8:
            raise ValueError("Haber süresi beklenmedik")
        with wave.open(str(tmp/"voice.wav"),"wb") as f:
            f.setparams((1,2,rate,0,"NONE","not compressed"))
            f.writeframes(b"".join(s+pause for s in samples))
        timeline=[]
        subs=[]
        elapsed=0
        for i,(line,duration) in enumerate(zip(lines,lengths)):
            path=tmp/f"card{i}.png"
            card(event,line,i,len(lines),path)
            timeline.extend([f"file '{path}'",f"duration {duration:.6f}"])
            subs += [str(i+1),f"{srtstamp(elapsed)} --> {srtstamp(elapsed+duration)}",line,""]
            elapsed+=duration
        timeline.append(f"file '{path}'")
        (tmp/"concat.txt").write_text("\n".join(timeline)+"\n")
        movie=tmp/"video.mp4"
        call(["ffmpeg","-hide_banner","-loglevel","error","-f","concat","-safe","0","-i",str(tmp/"concat.txt"),"-i",str(tmp/"voice.wav"),
              "-t",f"{seconds:.4f}","-vf","fps=30,format=yuv420p","-af","highpass=f=65,loudnorm=I=-16:TP=-1.5:LRA=11", 
              "-c:v","libx264","-preset","ultrafast","-crf","23","-threads","2","-c:a","aac","-b:a","96k","-movflags","+faststart",str(movie)])
        data=json.loads(call(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(movie)]).stdout)
        tracks={s["codec_type"]:s for s in data["streams"]}
        assert tracks["video"]["width"]==W and tracks["video"]["height"]==H and tracks["video"]["codec_name"]=="h264"
        assert tracks["audio"]["codec_name"]=="aac" and 20<=float(data["format"]["duration"])<=40
        call(["ffmpeg","-v","error","-threads","2","-i",str(movie),"-f","null","-"])
        (artifact/"video.mp4").write_bytes(movie.read_bytes())
        (artifact/"altyazi.srt").write_text("\n".join(subs)+"\n")
