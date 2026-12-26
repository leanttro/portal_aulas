"""JaaS (Jitsi as a Service, 8x8): configuração e geração do JWT no servidor.

Formato do token: https://developer.8x8.com/jaas/docs/api-keys-jwt
"""
import hashlib, hmac, logging, os, time
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

VALIDADE_SEGUNDOS = 600  # o token só precisa valer o suficiente para entrar
log = logging.getLogger(__name__)


def config():
    """Devolve (app_id, kid, chave) ou None se o JaaS não estiver configurado corretamente."""
    app_id = os.environ.get('JAAS_APP_ID', '').strip()
    kid = os.environ.get('JAAS_KEY_ID', '').strip()
    # Aceita a chave em uma linha só, com "\n" escrito no lugar das quebras.
    pem = os.environ.get('JAAS_PRIVATE_KEY', '').strip().replace('\\n', '\n')
    path = os.environ.get('JAAS_PRIVATE_KEY_PATH', '').strip()
    if not (app_id and kid and (pem or path)):
        return None
    try:
        if not pem:
            with open(path, encoding='utf-8') as f:
                pem = f.read()
        key = serialization.load_pem_private_key(pem.encode(), password=None)
        if not isinstance(key, RSAPrivateKey):
            raise ValueError('a chave não é RSA')
    except Exception as exc:  # chave errada não pode derrubar o site: volta ao meeting_url
        log.warning('JaaS desativado: não foi possível carregar a chave privada (%s).', type(exc).__name__)
        return None
    if '/' not in kid:  # o console mostra "AppID/código"; aceita também só o código
        kid = f'{app_id}/{kid}'
    return app_id, kid, key


def nome_da_sala(key, workshop_id):
    """Nome estável por oficina e impossível de adivinhar sem a chave privada."""
    segredo = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    sufixo = hmac.new(segredo, f'oficina:{workshop_id}'.encode(), hashlib.sha256).hexdigest()[:16]
    return f'oficina-{workshop_id}-{sufixo}'


def gerar_token(cfg, sala, user_id, nome, moderador):
    app_id, kid, key = cfg
    agora = int(time.time())
    payload = {
        'aud': 'jitsi', 'iss': 'chat', 'sub': app_id,
        'room': sala,  # nome literal: o token não serve para outra sala
        'nbf': agora - 10, 'exp': agora + VALIDADE_SEGUNDOS,
        'context': {
            'user': {'id': f'portal-{user_id}', 'name': nome, 'moderator': 'true' if moderador else 'false'},
            # Recursos cobrados à parte ou desnecessários ficam desligados.
            'features': {k: 'false' for k in ('livestreaming', 'recording', 'transcription', 'outbound-call', 'sip-inbound-call', 'sip-outbound-call')},
            'room': {'regex': False},
        },
    }
    return jwt.encode(payload, key, algorithm='RS256', headers={'kid': kid, 'typ': 'JWT'})
