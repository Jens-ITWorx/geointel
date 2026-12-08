# Bronbestanden voor beeld

Hier staan de originelen waaruit de webversies in `public/` gemaakt zijn.

Ze stonden eerder in `public/portfolio/`. Alles in `public/` wordt door Vite
ongewijzigd naar `dist/` gekopieerd, dus die 8,1 MB aan PNG's werd bij elke
build meegedeployed terwijl geen enkele regel code ernaar verwijst — alleen de
webp-versies worden gebruikt.

Een master hoort bewaard te blijven, maar niet in de map die de webserver
uitserveert. Wie een webversie opnieuw wil maken:

    python -c "from PIL import Image; im=Image.open('design-assets/portfolio/x.png'); \
      im.resize((1600, round(im.height*1600/im.width))).save('public/portfolio/x.webp','WEBP',quality=58,method=6)"
