# Eskişehir Haber Botu

0 TL bütçeli, yayın yapmayan pilot. Her saat :17’de GitHub Actions standart Linux üzerinde çalışır; GitHub zamanlamayı geciktirebilir. İş yalnızca bu kamuya açık depoda çalışır; ücretli API, deneme, sunucu veya kart yok. Ücretli Actions harcaması açılmamalı.

- ESKİ su kesintisi ve ESTRAM’ın tarihli gece tramvayı iptali duyuruları güvenli yapısal ayrıştırma ile video olabilir. Yerel RSS ve EBB adayları taranır ama ayrıca doğrulanmadıkları sürece video olmaz. EBB RSS ilk testte HTTP 500 döndürdü. Kaynak yoksa, iddia belirsizse veya haber kapsam dışındaysa üretim yok.
- Kişi, sokak, adres, hassas olay ve üçüncü taraf görüntüsü alınmaz. Özgün Türkçe anlatım, özgün grafikler; 1080×1920, 20–40 saniye, gömülü altyazı+SRT, kaynak ve açıklama. İstanbul saatine göre 5 haber/gün, en çok 1 haber/çalıştırma. Tekrar kaydı yalnızca özet kimlik ve tarih tutar.
- Ses: [Piper Antalia (Patientdesk.ai)](https://huggingface.co/ozgurguler/piper-tr-antalia-medium), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); sentetik. Model dosyalarının sürümü ve SHA-256 özetleri sabittir.

## iPad’de demo
Actions → Eskişehir Haber Botu → Run workflow → demo. Başarılı çalıştırmanın Artifacts bölümündeki demo-gercek-haber-degil dosyasını indir. Demo gerçek haber değildir. Gerçek haber dosyası kamuya açık Actions çıktısına konulmaz.

## Gerçek haber taslağına özel teslim
Telegram’da doğrulanmış @BotFather üzerinden ücretsiz bot oluştur, yeni botun kişisel sohbetini aç ve Başlat’a dokun. GitHub repo Settings → Secrets and variables → Actions → New repository secret üzerinden botun anahtarını TELEGRAM_BOT_TOKEN ve kendi kişisel sayısal sohbet kimliğini TELEGRAM_CHAT_ID adıyla ekle. Değerleri sohbetlere veya depo dosyalarına yazma. Grup veya kanal kullanılmaz.

Actions’da canli_test seçimi güncel doğrulanmış örnek varsa özel sohbet teslimini test eder. Anahtar bulunmadığında otomatik saatlik çalışma sadece kaynak tarar, gerçek taslak üretmez. Sosyal medya otomasyonu bulunmaz.

## Telegram olmadan yerel özel taslak
Python 3.11+, FFmpeg/ffprobe, DejaVu fontları gerekir. requirements.txt ile sanal ortamı kur; bash install_voice.sh MODEL_KLASÖRÜ komutuyla ağırlıkları doğrula. python bot.py scan --live-test ile güncel resmî örnek seç; python bot.py render --model MODEL_KLASÖRÜ/tr_TR-antalia-medium.onnx ile özel output klasörüne çıktı al. Bu dosyaları kamuya açık depoya koyma. python -m unittest -v komutu kaynak, tekrar ve kota testlerini çalıştırır.
