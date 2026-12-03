# Deploying भू DRISTI on Your Company Domain

## 1. Backend Environment (`backend/.env` or Cloud Env Vars)

```env
ENVIRONMENT=production
DATABASE_URL=postgresql://<user>:<password>@<host>:5432/<db>
SECRET_KEY=<64-char-cryptographic-secret>
FRONTEND_URL=https://bhudristi.yourcompany.com
COMPANY_DOMAIN=bhudristi.yourcompany.com
CORS_ORIGINS=https://bhudristi.yourcompany.com
USE_REAL_GEOSPATIAL=true
INFERENCE_BACKEND=auto
STORAGE_BACKEND=auto
TASK_RUNNER=auto
```

- Place `GeoSRNet_x4_best.pth` or `GeoSRNet_Asia_x4_best.pth` in `backend/models/`.
- Install CPU PyTorch in production (`pip install -r requirements.txt -r requirements-ml.txt`).
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.

## 2. Frontend Environment (`frontend/.env.local` or Vercel / Hosting Env Vars)

```env
NEXT_PUBLIC_API_BASE_URL=https://api.bhudristi.yourcompany.com
NEXT_PUBLIC_FIREBASE_API_KEY=<your-key>
NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=<your-auth-domain>
NEXT_PUBLIC_FIREBASE_PROJECT_ID=<your-project-id>
NEXT_PUBLIC_SUPABASE_URL=<your-supabase-url>
NEXT_PUBLIC_SUPABASE_ANON_KEY=<your-supabase-anon-key>
```

## 3. Auth Provider Allowlists (Required for Custom Domain)

1. **Firebase Console** → Authentication → Settings → **Authorized Domains** → Add `bhudristi.yourcompany.com`.
2. **Supabase Dashboard** → Authentication → URL Configuration → Set **Site URL** to `https://bhudristi.yourcompany.com` and add `https://bhudristi.yourcompany.com/**` to **Redirect URLs**.
