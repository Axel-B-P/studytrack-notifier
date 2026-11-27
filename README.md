# StudyTrack Notifier

Proceso automatizado que acompaña a [StudyTrack](https://github.com/TU-USUARIO/studytrack): lee los datos de la app a través de la API de Supabase y envía mails por Gmail.

## ¿Qué automatiza?
| Notificación | Cuándo | Contenido |
|---|---|---|
| ⏰ Aviso de exámenes | Diario, 7 / 3 / 1 días antes | Examen, materia y días restantes |
| 📖 Recordatorio de inactividad | Diario, tras 2 / 5 / 10 días sin estudiar | Aviso para retomar |
| 📊 Resumen semanal | Domingos 20:00 hs | Horas por materia vs. meta, racha, materia más descuidada |

## Arquitectura
```
GitHub Actions (cron) ──► notifier.py ──► Supabase (REST + Auth Admin API) ──► datos de StudyTrack
                               │
                               └──► Gmail SMTP ──► mail al estudiante
```

## Stack
Python 3.12 · requests · smtplib · GitHub Actions · Supabase API · Gmail SMTP

## Cómo usarlo
1. Forkeá/clonar este repo.
2. Creá una **contraseña de aplicación** de Gmail (requiere verificación en 2 pasos): https://myaccount.google.com/apppasswords
3. En el repo: *Settings → Secrets and variables → Actions* y cargá:
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_ROLE_KEY` (Supabase → Project Settings → API; **nunca** la publiques)
   - `GMAIL_USER`
   - `GMAIL_APP_PASSWORD`
4. Probalo a mano: pestaña *Actions → StudyTrack Notifier → Run workflow*.

### Ejecución local
```bash
pip install -r requirements.txt
cp .env.example .env   # completá los valores y exportalos
python notifier.py weekly --dry-run   # muestra el mail sin enviarlo
python notifier.py daily
```

## Decisiones de diseño
- **Service role key** para leer los datos de todos los usuarios (saltea RLS), guardada solo como secret.
- **Cron en UTC**: las horas están ajustadas a Argentina (UTC-3).
- Los recordatorios se envían solo en días puntuales para no generar spam.
