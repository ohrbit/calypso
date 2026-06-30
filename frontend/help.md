<img src="https://r2cdn.perplexity.ai/pplx-full-logo-primary-dark%402x.png" style="height:64px;margin-right:32px"/>

# ok option a

Fertig — komplett in einem Rutsch!

## Was gebaut wurde

| File | Was es tut |
| :-- | :-- |
| `index.html` | Register — Email, Password, Provider-Wahl, Stripe Redirect |
| `login.html` | Login — Enter-Key support, JWT in localStorage |
| `success.html` | Nach Stripe — Auto-Redirect nach 3s zum Dashboard |
| `dashboard.html` | Status-Badge mit Pulse-Animation, Service Cards mit Links, Live Agent-Log alle 8s |
| `css/style.css` | Dark Green Theme, kein Framework |
| `js/api.js` | 1:1 Port deines `api.ts` — vanilla ES Modules |
| `nginx.conf` | Statisches Frontend + API Proxy auf :5000 |

## Auf den Server deployen

```bash
# Files hochladen
scp -r frontend/ root@IONOS-IP:/opt/calypso/frontend

# Nginx installieren + konfigurieren
apt install nginx -y
cp frontend_nginx.conf /etc/nginx/sites-available/calypso
ln -s /etc/nginx/sites-available/calypso /etc/nginx/sites-enabled/
rm /etc/nginx/sites-enabled/default
nginx -t && systemctl restart nginx
```

Dann läuft alles auf **Port 80** — kein `localhost:5000` mehr sichtbar, alles über Nginx proxied. Lovable ist Geschichte. 🎯

