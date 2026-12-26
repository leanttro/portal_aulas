# Leanttro | AI-First Development

Portal inicial em Flask para apresentar a metodologia, publicar conteúdos e administrar alunos, aulas e créditos.

## Requisitos
- Python 3.11+ (ou Docker)
- Navegador atualizado
- Para sala ao vivo: conexão com Jitsi Meet

## Rodar localmente
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Copie .env.example para .env e defina SECRET_KEY e ADMIN_PASSWORD.
python app.py
```
Abra http://127.0.0.1:5000. O catálogo público fica em `/oficinas`; a área de participações do aluno em `/minhas-participacoes`; o pedido de desenvolvimento individual em `/desenvolvimento-particular`; e o painel educacional em `/admin/educacao`.

> O app lê variáveis de ambiente. Para desenvolvimento, os valores padrão do administrador são `admin@leanttro.com` e `TroqueEstaSenha123!`. Altere-os antes de qualquer publicação. Em produção, configure as variáveis no painel do host; não envie `.env` ao GitHub.

## Docker
```bash
docker build -t leanttro-ai-first .
docker run --rm -p 5000:5000 \
  -e SECRET_KEY='uma-chave-forte' \
  -e ADMIN_PASSWORD='uma-senha-forte' \
  -v leanttro-data:/app/instance leanttro-ai-first
```

## Primeiro acesso administrativo
- E-mail inicial: `admin@leanttro.com` (ou `ADMIN_EMAIL`)
- Defina `ADMIN_EMAIL` e `ADMIN_PASSWORD` antes do primeiro início em produção.
- Se `ADMIN_PASSWORD` não for definida, o primeiro boot gera uma senha aleatória e a informa no log do container. Guarde-a e configure uma senha forte fixa no ambiente.

## O que já está implementado
- Cadastro gratuito e login de alunos.
- Área do aluno com saldo, agenda e histórico.
- Agenda e aulas legadas preservadas para compatibilidade.
- Catálogo de oficinas práticas independentes, com duração máxima de 3 horas e capacidade máxima de 5 participantes.
- Solicitações de inscrição e confirmação manual por pagamento direto ou crédito.
- Pacote avulso (1 participação) e pacote de 4 participações, com preços configuráveis no painel.
- Carteira de participações separada da carteira monetária legada, com extrato e ajustes manuais.
- Pedidos de compra pendentes e liberação manual após conferência do pagamento.
- Solicitações de desenvolvimento particular com análise administrativa.
- Edição de oficinas, status, materiais, link de sala e visualização de inscritos.
- Painel educacional separado em `/admin/educacao`.
- Biblioteca/conteúdos existentes preservados.
- Níveis de conteúdo: público, cadastrado e aluno.
- Sala Jitsi incorporada quando a aula tiver uma URL de reunião.

## Pontos que precisam ser concluídos antes de produção
- Fluxo seguro de recuperação de senha por e-mail (SMTP Zoho ainda não foi ligado).
- Política de cancelamento com estorno automático e regras revisadas juridicamente.
- Testes reais de áudio, vídeo, compartilhamento de tela e entrada simultânea PC/celular no Jitsi.
- Política de privacidade, termos, consentimento e retenção de dados (LGPD).
- Rate limiting, logs operacionais, backups automatizados e testes de segurança adicionais.
- Fluxo de presença (marcar presença/falta) e edição/gestão avançada de materiais anexados.
- Interface para editar aulas/conteúdos e gestão detalhada de permissões.
- Nenhum gateway ou pagamento automático está integrado nesta fase. Os pedidos são conferidos manualmente no painel; a confirmação pode liberar créditos ou uma oficina específica.

A integração Jitsi usa o domínio público `meet.jit.si` como opção padrão. É um serviço compartilhado, sem SLA ou garantia de capacidade. Para operação comercial recorrente, avalie instância própria ou fornecedor gerenciado.

## Estrutura
- `app.py`: rotas, autenticação e persistência SQLite.
- `templates/`: páginas HTML, CSS e JavaScript por página.
- `instance/`: banco SQLite persistente (não versionar).

## Proteção CSRF

A aplicação utiliza proteção CSRF nativa, baseada em token aleatório associado à sessão, para validar todas as requisições POST.
Os formulários HTML enviam o campo `csrf_token`, inclusive o formulário de encerramento
de sessão. Configure uma `SECRET_KEY` forte e persistente no ambiente de produção;
sem essa configuração, o aplicativo gera uma chave aleatória a cada inicialização,
o que invalida sessões e tokens anteriores após reinicializações.
