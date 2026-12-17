# API Cifras — Meu Repertório (instalação de teste privada)

Fork adaptado do projeto comunitário de mmiiranda. Não é uma API oficial do Cifra Club. Os contratos GET /artist/<slug> e GET /cifra?url=... permanecem compatíveis com o APK Meu Repertório 3.1.

## Render

- Language: Python 3
- Build: pip install -r requirements.txt
- Start: gunicorn --workers 1 --threads 2 --timeout 45 --bind 0.0.0.0:$PORT app:app
- Health Check Path: /health
- Compute: Free para teste
- Environment Variable CIFRA_API_TOKEN: use Generate; configure uma chave aleatória de 32–256 caracteres. Nunca publique ou faça commit da chave. A chave precisa ser configurada no APK 3.1 (chave própria do servidor, não Jam Jam ou AudD).

GET /health não exige autenticação e mostra o estado e o modo. Todas as rotas de consulta exigem Authorization: Bearer <chave> e limitam as consultas autenticadas a 20 por minuto em um worker único. Sem configuração válida de chave, as consultas falham com 503. Debug e CORS foram desabilitados. O servidor não recebe áudio e não guarda repertórios.

## Teste demonstrativo (padrão)

O modo padrão é demo, sem consultas a qualquer site musical. No APK escolha API Cifras, artista "Meu Repertório", título "Canção de teste". A cifra original de demonstração é marcada demo=true, e o APK não apresenta o endereço interno ilustrativo da rota como fonte real. O endpoint /health deve mostrar mode=demo. O teste comprova conectividade e importação, não acesso ao catálogo do Cifra Club.

## Consulta real (somente após permissão)

O administrador pode ativar a consulta por página específica autorizada com CIFRA_LIVE_ENABLED=1 e CIFRA_ALLOWED_SONGS contendo os caminhos exatos artista/musica separados por vírgulas. Não habilite sem autorização para obtenção e guarda do conteúdo. Sem caminhos autorizados, nenhuma música real é consultada. As páginas listadas são derivadas da allowlist, não do catálogo completo. O servidor constrói um URL HTTPS fixo para cada caminho permitido, não segue redirecionamentos, impõe limites de bytes e tempo, e retorna status de bloqueio sem tentar contorná-lo. A extração continua experimental, limitada ao texto de <pre>; não garante metadados nem cifras quando o site alterar a estrutura.

O scraper.py original fica no fork como referência histórica; não é carregado pelo app.py protegido. Não o execute/importe como serviço público.

## Teste local

python -m unittest -v test_security

O arquivo de teste usa chaves fictícias e respostas simuladas exclusivamente. Nunca usa o catálogo real.
