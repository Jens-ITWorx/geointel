# Bronbestanden voor beeld

`portfolio/` bevat de originelen van de beelden uit eerdere versies van de
landingspagina. De huidige pagina gebruikt ze niet meer; ze toont een opname
van de werkbank zelf (`public/portfolio/geointel-werkbank.webp`).

Ze stonden eerder in `public/portfolio/`. Alles in `public/` wordt door Vite
ongewijzigd naar `dist/` gekopieerd, dus die 8,1 MB aan PNG's werd bij elke
build meegedeployed terwijl geen enkele regel code ernaar verwijst — alleen de
webp-versies werden gebruikt.

Een master hoort bewaard te blijven, maar niet in de map die de webserver
uitserveert. Wie een webversie opnieuw wil maken:

    python -c "from PIL import Image; im=Image.open('design-assets/portfolio/x.png'); \
      im.resize((1600, round(im.height*1600/im.width))).save('public/portfolio/x.webp','WEBP',quality=58,method=6)"
