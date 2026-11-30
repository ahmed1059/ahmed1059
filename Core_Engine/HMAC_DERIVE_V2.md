# تشخيص HMAC بعد #138 — hmac-derive-v2

## السبب
`PORTAL_HMAC_SECRET` قد يظهر «محفوظاً» في Apps Secrets دون أن يصل إلى `os.environ` على المضيف المنشور.
`/health` كان يقرأ المادة عبر `HMAC_SECRET_KEYS` فقط؛ عند الفراغ يبقى `session_hmac_configured=false`
رغم `owner_env_ready=true`، فيوقف سكربت الدخول عند البوابة.

## الإصلاح
1. أسماء بديلة: `PORTAL_HMAC_SECRET` ثم `SESSION_HMAC_SECRET` / `SAAD_HMAC_SECRET` / `APP_HMAC_SECRET` / `HMAC_SECRET`.
2. إن غابت المادة المحقونة (أو ضعيفة/قصيرة) يُشتق مفتاح آمن من هوية+كلمة المالك (`derived_owner`) — بلا ثابت في المصدر.
3. `/health` يعيد: `session_hmac_source` و`session_hmac_fail_reason` و`session_hmac_key_present` و`owner_login_build=hmac-derive-v2`.

## بعد الدمج
Publish/Republish على `saad-school-trial` فقط — لا حاجة لتغيير قيمة السر إن كان المالك جاهزاً.
