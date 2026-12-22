# Eskişehir Haber Postu

0 TL bütçeli, **özel inceleme taslağı** pilotu. Ses, video, yapay görsel ya da otomatik sosyal medya yayını yok. GitHub Actions standart Linux’ta saatte bir (:17) tarama planlar; GitHub geciktirebilir. İş yalnız bu kamuya açık depoda çalışır. Kart, ücretli API, deneme veya ücretli sunucu yok.

- ESKİ su kesintileri ve ESTRAM’ın tarihli gece tramvayı iptalleri, resmî kaynağın doğrulanabilir alanlarından kısa Türkçe post metni olur. Diğer yerel RSS ve belediye haberleri şu an aday taramasıdır, otomatik taslağa alınmaz.
- Bir habere ait hakları ve kimliği doğrulanmış **1 fotoğraf** varsa tek post; **2–4 fotoğraf** varsa kaydırmalı post taslağı. Fotoğraflar kırpılmadan 1080×1350 JPEG’e sığdırılır, EXIF kaldırılır. Başlık, kaynak, fotoğrafçı ve lisans/atıf ayrı açıklama dosyasında yer alır.
- **Doğru fotoğraf yoksa:** güncel ve önemli, resmî kaynağı doğrulanmış haber için özgün tipografik haber kartı (1080×1350); diğerinde yalnızca metin. SON DAKİKA sadece en çok 90 dakika önce başlayan ve bitişi açıklanmamış aktif kesinti için; planlı değişiklik DUYURU, güncel ve giderilmiş kesinti GÜNDEM olur. RSS/OG görseli, başka olayın fotoğrafı, arşiv/stok, ekran görüntüsü ve yapay görsel kullanma. Geçerli lisans bir fotoğrafın söz konusu olayı gösterdiğini kanıtlamaz. Fotoğraf kaydı editör tarafından olay ve mahremiyet açısından doğrulanır.
- Kişi veya özel adres metne alınmaz. İstanbul saatiyle günde en fazla beş, her çalıştırmada en fazla bir inceleme taslağı. Gerçek taslak kamuya açık GitHub çıktısına konmaz.

## Fotoğraf kaydı
Deponun photo_manifest.json dosyası başlangıçta boştur. Kaydı yalnız fotoğrafı ve olayı doğrulayan editör ekler: haberin anonim kimliğine bir liste, her girişe commons_file (tam File:… başlığı), license (cc0, cc-by-4.0 veya cc-by-sa-4.0), fotoğrafın SHA-256 değeri sha256, exact_event_reviewed, no_ai_or_archival ve privacy_reviewed için true; resmî kayıtla eşleşen event_source ve event_timestamp. İsteğe bağlı kayıt için bile anahtar, özel bilgi ve özel fotoğraf konmaz. Kodu kaynak lisansı, atıf, fotoğraf boyutu, indirme özeti ve değişmiş dosya için tekrar denetler. CC BY-SA fotoğrafın boyutlandırılmış sürümü aynı koşullarla dağıtılır. Bir öğe doğrulanmazsa düşürülür; eksik görsel başka görselle yer değiştirmez.

## Özel inceleme
iPad’den Actions → Eskişehir Haber Postu → Run workflow → demo, yalnız kurgusal kart ve metin çıktısı indirir. Gerçek taslak Telegram için GitHub Settings → Secrets and variables → Actions’ta TELEGRAM_BOT_TOKEN ve kişisel TELEGRAM_CHAT_ID saklanır. Önce Telegram’da kendi botunun özel sohbetini başlat. Değerleri sohbetlere/depo dosyalarına yazma. Ayarlar yoksa saatlik iş tarama yapar ama gerçek taslak oluşturmaz. canli_test, mevcut resmî aday varsa kişisel teslimi sınar; yoksa video veya post uydurmaz.

Telegram olmadan, teknik yerel önizleme: python3 bot.py scan --live-test ve python3 bot.py render. Gerçek çıktı output dizinine gider; depoya eklenmez. Kart veya fotoğraf üretimi için Pillow kurulumu: pip install -r requirements.txt. python3 -m unittest -v ile testleri çalıştır.
