# ffzapi — servidor de licenças FFZTRICK

## Iniciar localmente (Windows)
1. Instale Python 3.10+.
2. Execute `run_windows.bat`.
3. Abra http://127.0.0.1:5000/login.
4. Login inicial: `ffz` / `trickffz67`.

O primeiro início cria `ffzapi.sqlite3`. Senha armazenada como hash Werkzeug.

## API
`POST /api/v1/license/activate` JSON: `{"key":"FFZ-...","hwid":"<sha256>"}`.
Uma licença só pode ser vinculada ao primeiro HWID; outro PC recebe HTTP 403.
`GET /health` informa estado do serviço.

## Configuração
Antes de expor na internet, defina `FFZAPI_SECRET` e `FFZAPI_ADMIN_PASSWORD` com valores fortes,
use HTTPS/reverse proxy e restrinja o acesso administrativo. O usuário/senha inicial solicitados
são credenciais de bootstrap e devem ser alterados em produção. Não publique a porta Flask diretamente.
Configure `FFZAPI_URL` no Windows client para o endereço HTTPS do servidor.
O servidor padrão escuta em 127.0.0.1 para uso local; para servidor remoto configure `FFZAPI_HOST=0.0.0.0`.
