from datetime import datetime, timedelta
from importlib.util import find_spec
import tempfile
from pathlib import Path
from argparse import Namespace
from unittest import TestCase, main, skipUnless
from unittest.mock import patch
import bot
import photo_post

NOW=datetime(2026,12,22,13,20,tzinfo=bot.TZ)
NOTE=("""<h2 class="no-margin-top">Odunpazarı İlçesi 71 Evler Mahallesi Bir Sokak</h2>
<p>Mahallenin bir kısmında 22.12.2026 tarihinde saat 11:40 civarında su kesintisi yapılmıştır.
22.12.2026 tarihinde saat 12:30 itibarıyla su verilmeye başlanmıştır.</p>""").encode()
TRAM=('''<div class="testimonial-content testimonials-carousel"><h5>Duyuru</h5>19.05.2026 <br>
<span>21 MAYIS 2026 (Çarşamba'yı Perşembe'ye bağlayan gece) BAKIM ONARIM FAALİYETLERİ NEDENİYLE GECE TRAMVAY SEFERLERİ YAPILAMAYACAKTIR.</span></div>''').encode()

class BotTest(TestCase):
    def test_source_and_privacy(self):
        a=bot.eski_items(NOTE,NOW)
        self.assertEqual(len(a),1)
        self.assertEqual(a[0]["status"],"restored")
        self.assertEqual(a[0]["neighborhood"],"71 Evler")
        self.assertNotIn("Bir Sokak",str(a))
        self.assertEqual(bot.eski_items(NOTE,NOW+timedelta(days=3)),[])
    def test_transport_recency_and_dedup(self):
        self.assertEqual(len(bot.estram_items(TRAM+TRAM,datetime(2026,5,20,tzinfo=bot.TZ))),1)
        self.assertEqual(bot.estram_items(TRAM,NOW),[])
    def test_cap_and_duplicates(self):
        with tempfile.TemporaryDirectory() as d:
            a=Namespace(state=Path(d)/"state.json",queue=Path(d)/"queue.json")
            day=NOW.date().isoformat()
            e=bot.eski_items(NOTE,NOW)[0]
            bot.save_json(a.queue,{"day":day,"events":[e,e]})
            with patch("bot.render") as render:
                bot.render_queue(a,NOW)
                bot.render_queue(a,NOW)
                self.assertEqual(render.call_count,1)
            bot.save_json(a.state,{"days":{day:5},"events":{}})
            with patch("bot.render") as render:
                bot.render_queue(a,NOW)
                render.assert_not_called()
    def test_unsafe_xml_rejected(self):
        with self.assertRaises(ValueError):
            bot.rss_source({},b"<!DOCTYPE x [<!ENTITY y 'z'>]><x>hello</x>",NOW)

    def test_photo_default_and_wrong_event_drop(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d)
            e=bot.eski_items(NOTE,NOW)[0]
            manifest=d/"photos.json"
            bot.save_json(manifest,{e["id"]:[{"exact_event_reviewed": True, "no_ai_or_archival":True,
                "privacy_reviewed":True,"event_source":bot.ESKI,"event_timestamp":"different-event"}]})
            with patch("photo_post.commons") as fetch:
                self.assertEqual(photo_post.prepare(e,d,manifest),[])
                fetch.assert_not_called()
            manifest.write_text("{}")
            bot.render(Namespace(out=d,photo_catalog=manifest),e,NOW+timedelta(hours=4))
            self.assertEqual(list((d/e["id"]).glob("*.jpg")),[])
            self.assertIn("Yalnız metin",(d/e["id"]/"aciklama.txt").read_text())
    def test_photo_provider_wrong_license_rejected(self):
        with patch("photo_post.safe_get") as fetch:
            fetch.return_value=b'{"query":{"pages":[{"imageinfo":[{"extmetadata":{"LicenseUrl":{"value":"https://creativecommons.org/licenses/by-nc/4.0/"}}}]}]}}'
            with self.assertRaises(ValueError):
                photo_post.commons({"commons_file":"File:Ornek.jpg","license":"cc-by-4.0"})
            self.assertEqual(fetch.call_count,1)

    def test_editorial_urgency(self):
        e=bot.eski_items(NOTE,NOW)[0]
        self.assertEqual(bot.editorial_label(e,NOW),"GÜNDEM")
        self.assertIsNone(bot.editorial_label(e,NOW+timedelta(hours=4)))
        active=dict(e,status="active", timestamp=(NOW-timedelta(minutes=30)).isoformat(),restored=None)
        self.assertEqual(bot.editorial_label(active,NOW),"SON DAKİKA")
        self.assertEqual(bot.editorial_label(active,NOW+timedelta(hours=2)),"GÜNDEM")
        self.assertIsNone(bot.editorial_label(dict(active,sources=[]),NOW))
        self.assertEqual(bot.editorial_label(dict(e,status="planned",timestamp=(NOW+timedelta(minutes=30)).isoformat()),NOW),"DUYURU")

    @skipUnless(find_spec("PIL"),"Pillow integration")
    def test_actual_style_card_and_synthetic_demo(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as target:
            folder=Path(target)
            manifest=folder/"photos.json"
            manifest.write_text("{}")
            a=Namespace(out=folder,photo_catalog=manifest)
            e=bot.eski_items(NOTE,NOW)[0]
            for expected,event in [("GÜNDEM",e),("ÖRNEK",{"id":"demo","demo":True,"headline":"Kurgusal test kartı","sources":[]})]:
                bot.render(a,event,NOW)
                result=folder/event["id"]
                import json
                info=json.loads((result/"haber.json").read_text())
                self.assertEqual(info["kart"]["etiket"],expected)
                self.assertEqual(info["görseller"],[])
                self.assertFalse(info["otomatik_yayın"])
                with Image.open(result/"haber-karti.jpg") as im:
                    self.assertEqual(im.size,(1080,1350))
                    self.assertFalse(im.getexif())
                    im.verify()

    def test_odunpazari_explicit_event_only(self):
        raw=('<div class="main-txt col-md-12"><br><small>15 Aralık 2026 Salı</small><div class="engCev"><p>'
             'Ege türküleri. 23 Aralık Çarşamba günü saat 20.00’de Hasan Polatkan Kültür Merkezi’nde '
             'düzenlenecek konser ücretsiz olarak gerçekleştirilecek.</p></div></div>').encode()
        path="/guncel/haberler/genel-haberler/odunpazari-nda-ege-turkuleri-yankilanacak"
        url=bot.OD_ORIGIN+path
        a=bot.od_event(raw,url,NOW)
        self.assertIsNotNone(a)
        self.assertEqual(a["id"],"8e0c2eb9a642cb9695963fb7")
        self.assertEqual(a["timestamp"],"2026-12-23T20:00:00+03:00")
        self.assertEqual(bot.editorial_label(a,NOW),"ETKİNLİK")
        self.assertIn("Hasan Polatkan",bot.script(a)[0])
        self.assertIsNone(bot.od_event(raw.replace("ücretsiz".encode(),"ücretli".encode()),url,NOW))
        self.assertIsNone(bot.od_event(raw.replace("Çarşamba".encode(),"Perşembe".encode()),url,NOW))
        self.assertIsNone(bot.od_event(raw.replace(b"</p>",b" Etkinlik iptal edildi.</p>"),url,NOW))
        self.assertIsNone(bot.od_event(raw,url,NOW+timedelta(days=2)))
        self.assertIsNone(bot.od_event(raw,"https://unverified.example"+path,NOW))
        listing=f'<a href="{path}" class="news-list-image"></a><a href="https://example.net/a" class="news-list-image"></a>'.encode()
        self.assertEqual(bot.od_event_paths(listing),[path])

if __name__=="__main__":
    main()
