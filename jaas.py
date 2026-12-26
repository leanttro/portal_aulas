"""JaaS (Jitsi as a Service, 8x8): configuração e geração do JWT no servidor.

Formato do token: https://developer.8x8.com/jaas/docs/api-keys-jwt
"""
import hashlib, hmac, logging, os, re, time
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

VALIDADE_SEGUNDOS = 600  # o token só precisa valer o suficiente para entrar
log = logging.getLogger(__name__)


def _arrumar_pem(texto):
    """Aceita a chave colada com aspas, com "\\n" escrito ou sem as quebras de linha."""
    texto = texto.strip().strip('"\'').replace('\\n', '\n')
    m = re.search(r'-----BEGIN ([A-Z ]+)-----(.*?)-----END \1-----', texto, re.S)
    if not m:
        raise ValueError('a chave está incompleta: faltam as linhas BEGIN e END, ou é a chave errada')
    corpo = ''.join(m.group(2).split())
    linhas = '\n'.join(corpo[i:i + 64] for i in range(0, len(corpo), 64))
    return f'-----BEGIN {m.group(1)}-----\n{linhas}\n-----END {m.group(1)}-----\n'


def _carregar():
    """Devolve (configuração, None) ou (None, motivo de o JaaS estar desligado)."""
    app_id = os.environ.get('JAAS_APP_ID', '').strip()
    kid = os.environ.get('JAAS_KEY_ID', '').strip()
    pem = os.environ.get('JAAS_PRIVATE_KEY', '').strip()
    path = os.environ.get('JAAS_PRIVATE_KEY_PATH', '').strip()
    faltam = [nome for nome, valor in (('JAAS_APP_ID', app_id), ('JAAS_KEY_ID', kid), ('JAAS_PRIVATE_KEY', pem or path)) if not valor]
    if faltam:
        return None, 'o servidor não recebeu: ' + ', '.join(faltam)
    try:
        if not pem:
            with open(path, encoding='utf-8') as f:
                pem = f.read()
        if 'PUBLIC KEY' in pem:
            raise ValueError('foi colada a chave pública; use a privada')
        key = serialization.load_pem_private_key(_arrumar_pem(pem).encode(), password=None)
        if not isinstance(key, RSAPrivateKey):
            raise ValueError('a chave não é RSA')
    except FileNotFoundError:
        return None, 'o arquivo indicado em JAAS_PRIVATE_KEY_PATH não existe'
    except ValueError as exc:
        texto = str(exc)
        return None, texto if texto.startswith(('a chave', 'foi colada')) else 'a chave privada está corrompida; copie o arquivo inteiro de novo'
    except Exception as exc:  # erro na chave não pode derrubar o site
        return None, f'não foi possível ler a chave privada ({type(exc).__name__})'
    if '/' not in kid:  # o console mostra "AppID/código"; aceita também só o código
        kid = f'{app_id}/{kid}'
    return (app_id, kid, key), None


def config():
    """Devolve (app_id, kid, chave) ou None; nesse caso os botões usam o meeting_url."""
    cfg, erro = _carregar()
    if erro:
        log.warning('JaaS desativado: %s.', erro)
    return cfg


def motivo():
    return _carregar()[1]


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
