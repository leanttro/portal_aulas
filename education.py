"""Módulo incremental da frente educacional Leanttro. Mantém o núcleo legado intacto."""
import os, re, secrets
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, make_response, send_file, send_from_directory
from app import app, db, current_user, login_required, admin_required, DB_PATH
import jaas
app.add_template_global(jaas.motivo,'motivo_jaas')

education = Blueprint('education', __name__)

# Anexos ficam ao lado do banco, no volume persistente (/app/instance/materiais).
PASTA_MATERIAIS = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), 'materiais')
IMAGENS = ('png','jpg','jpeg','gif','webp')
# Sem HTML e SVG, que poderiam executar script dentro do portal.
EXTENSOES = IMAGENS + ('pdf','txt','md','csv','zip','doc','docx','xls','xlsx','ppt','pptx')
LIMITE_ENVIO_MB = 20
app.config['MAX_CONTENT_LENGTH'] = LIMITE_ENVIO_MB * 1024 * 1024

@app.errorhandler(413)
def envio_grande(e):
    flash(f'Arquivos grandes demais. O limite é de {LIMITE_ENVIO_MB} MB por envio.','error')
    return redirect(request.path.removesuffix('/arquivos'))

# A capa aparece nas páginas públicas, por isso fica separada dos anexos.
PASTA_CAPAS = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), 'capas')

def salvar_capa():
    """Salva a imagem enviada no campo "capa" e devolve o endereço dela; None se nada foi enviado."""
    arquivo=request.files.get('capa')
    if not arquivo or not arquivo.filename: return None
    ext=arquivo.filename.rsplit('.',1)[-1].lower()
    if ext not in IMAGENS: raise ValueError('A capa precisa ser uma imagem PNG, JPG, GIF ou WEBP.')
    nome=f'{secrets.token_hex(16)}.{ext}'
    os.makedirs(PASTA_CAPAS,exist_ok=True)
    arquivo.save(os.path.join(PASTA_CAPAS,nome))
    return url_for('education.capa',nome=nome)

def arquivos_da_oficina(wid):
    return db().execute('SELECT * FROM workshop_files WHERE workshop_id=? ORDER BY id',(wid,)).fetchall()

def tem_acesso(wid):
    u=current_user()
    return u['role']=='admin' or bool(db().execute("SELECT 1 FROM workshop_enrollments WHERE workshop_id=? AND user_id=? AND status='confirmed'",(wid,u['id'])).fetchone())

@app.template_global()
def eh_imagem(nome):
    return nome.rsplit('.',1)[-1].lower() in IMAGENS

def now(): return datetime.now().isoformat(timespec='minutes')

def init_education_db():
    conn=db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS workshops(id INTEGER PRIMARY KEY,title TEXT NOT NULL,description TEXT DEFAULT '',project TEXT DEFAULT '',image_url TEXT DEFAULT '',starts_at TEXT NOT NULL,duration_minutes INTEGER NOT NULL DEFAULT 180 CHECK(duration_minutes BETWEEN 1 AND 180),capacity INTEGER NOT NULL DEFAULT 5 CHECK(capacity BETWEEN 1 AND 5),objective TEXT DEFAULT '',topics TEXT DEFAULT '',materials TEXT DEFAULT '',meeting_url TEXT DEFAULT '',status TEXT NOT NULL DEFAULT 'open',created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS workshop_enrollments(id INTEGER PRIMARY KEY,workshop_id INTEGER NOT NULL REFERENCES workshops(id),user_id INTEGER NOT NULL REFERENCES users(id),status TEXT NOT NULL DEFAULT 'pending_payment',attendance TEXT DEFAULT 'pending',created_at TEXT NOT NULL,confirmed_at TEXT,UNIQUE(workshop_id,user_id));
    CREATE TABLE IF NOT EXISTS student_credits(user_id INTEGER PRIMARY KEY REFERENCES users(id),balance INTEGER NOT NULL DEFAULT 0,updated_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS credit_ledger(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),amount INTEGER NOT NULL,description TEXT NOT NULL,reference_type TEXT DEFAULT '',reference_id INTEGER,created_at TEXT NOT NULL,admin_id INTEGER REFERENCES users(id));
    CREATE TABLE IF NOT EXISTS purchase_requests(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),package_type TEXT NOT NULL,credits INTEGER NOT NULL,amount_cents INTEGER NOT NULL,status TEXT NOT NULL DEFAULT 'pending',payment_note TEXT DEFAULT '',created_at TEXT NOT NULL,confirmed_at TEXT,admin_id INTEGER REFERENCES users(id));
    CREATE TABLE IF NOT EXISTS private_project_requests(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),title TEXT NOT NULL,description TEXT NOT NULL,desired_outcome TEXT DEFAULT '',status TEXT NOT NULL DEFAULT 'new',admin_note TEXT DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS workshop_files(id INTEGER PRIMARY KEY,workshop_id INTEGER NOT NULL REFERENCES workshops(id),original_name TEXT NOT NULL,stored_name TEXT NOT NULL,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS portal_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    """)
    defaults={'workshop_single_price_cents':'5000','workshop_pack_price_cents':'12000','payment_instructions':'Entre em contato com a Leanttro pelo WhatsApp para receber as instruções de pagamento.'}
    for k,v in defaults.items(): conn.execute('INSERT OR IGNORE INTO portal_settings(key,value) VALUES(?,?)',(k,v))
    for u in conn.execute('SELECT id FROM users').fetchall():
        conn.execute('INSERT OR IGNORE INTO student_credits(user_id,balance,updated_at) VALUES(?,0,?)',(u['id'],now()))
    conn.commit()

def proximas():
    return db().execute("""SELECT w.*,(SELECT COUNT(*) FROM workshop_enrollments e WHERE e.workshop_id=w.id AND e.status IN ('confirmed','pending_payment')) booked
        FROM workshops w WHERE w.status IN ('planned','open','full') AND w.starts_at>=? ORDER BY w.starts_at""",(datetime.now().strftime('%Y-%m-%d'),)).fetchall()

# Link que o próprio painel cria quando o campo fica vazio: não conta como link colado pelo admin.
LINK_AUTOMATICO = re.compile(r'https://meet\.jit\.si/leanttro-[0-9a-f]{12}')

def usa_jaas(meeting_url):
    link=(meeting_url or '').strip()
    return (not link or bool(LINK_AUTOMATICO.fullmatch(link))) and jaas.config() is not None

@education.app_template_global()
def link_sala(wid, meeting_url):
    """Destino dos botões de entrar: a sala do portal ou, como antes, o meeting_url."""
    return url_for('education.sala',wid=wid) if usa_jaas(meeting_url) else (meeting_url or '')

@education.route('/sala/<int:wid>')
@login_required
def sala(wid):
    conn=db(); u=current_user(); admin=u['role']=='admin'
    if not tem_acesso(wid): abort(403)
    w=conn.execute('SELECT * FROM workshops WHERE id=?',(wid,)).fetchone()
    if not w: abort(404)
    reuniao=None
    if usa_jaas(w['meeting_url']):
        cfg=jaas.config(); nome=jaas.nome_da_sala(cfg[2],wid)
        reuniao={'app_id':cfg[0],'sala':f'{cfg[0]}/{nome}','jwt':jaas.gerar_token(cfg,nome,u['id'],u['name'],admin)}
    elif w['meeting_url']:
        return redirect(w['meeting_url'])
    resposta=make_response(render_template("portal.html", page="sala",w=w,reuniao=reuniao,arquivos=arquivos_da_oficina(wid)))
    resposta.headers['Cache-Control']='no-store'  # a página carrega um token pessoal
    return resposta

@education.route('/material/<int:fid>')
@login_required
def material(fid):
    a=db().execute('SELECT * FROM workshop_files WHERE id=?',(fid,)).fetchone()
    if not a: abort(404)
    if not tem_acesso(a['workshop_id']): abort(403)
    caminho=os.path.join(PASTA_MATERIAIS,a['stored_name'])
    if not os.path.isfile(caminho): abort(404)
    # Imagem e PDF abrem no navegador; o resto é baixado.
    abre=eh_imagem(a['original_name']) or a['original_name'].lower().endswith('.pdf')
    resposta=send_file(caminho,download_name=a['original_name'],as_attachment=not abre)
    resposta.headers['Cache-Control']='private, no-store'
    resposta.headers['X-Content-Type-Options']='nosniff'
    return resposta

@education.route('/admin/educacao/oficina/<int:wid>/arquivos',methods=['POST'])
@admin_required
def upload_material(wid):
    conn=db()
    if not conn.execute('SELECT 1 FROM workshops WHERE id=?',(wid,)).fetchone(): abort(404)
    enviados=0; recusados=[]
    for arquivo in request.files.getlist('arquivos'):
        nome=os.path.basename((arquivo.filename or '').replace('\\','/')).strip()
        if not nome: continue
        ext=nome.rsplit('.',1)[-1].lower() if '.' in nome else ''
        if ext not in EXTENSOES: recusados.append(nome); continue
        guardado=f'{secrets.token_hex(16)}.{ext}'
        os.makedirs(PASTA_MATERIAIS,exist_ok=True)
        arquivo.save(os.path.join(PASTA_MATERIAIS,guardado))
        conn.execute('INSERT INTO workshop_files(workshop_id,original_name,stored_name,created_at) VALUES(?,?,?,?)',(wid,nome,guardado,now())); enviados+=1
    conn.commit()
    if enviados: flash(f'{enviados} arquivo(s) anexado(s).','success')
    if recusados: flash('Tipo de arquivo não aceito: '+', '.join(recusados),'error')
    if not enviados and not recusados: flash('Escolha um arquivo para enviar.','error')
    return redirect(url_for('education.edit_workshop',wid=wid))

@education.route('/admin/educacao/arquivo/<int:fid>/excluir',methods=['POST'])
@admin_required
def delete_material(fid):
    conn=db(); a=conn.execute('SELECT * FROM workshop_files WHERE id=?',(fid,)).fetchone()
    if not a: abort(404)
    conn.execute('DELETE FROM workshop_files WHERE id=?',(fid,)); conn.commit()
    try: os.remove(os.path.join(PASTA_MATERIAIS,a['stored_name']))
    except FileNotFoundError: pass
    flash('Arquivo removido.','info')
    return redirect(url_for('education.edit_workshop',wid=a['workshop_id']))

@education.route('/capa/<nome>')
def capa(nome):
    if not eh_imagem(nome): abort(404)
    resposta=send_from_directory(PASTA_CAPAS,nome)
    resposta.headers['X-Content-Type-Options']='nosniff'
    return resposta

@education.route('/oficinas')
def workshops():
    return render_template("portal.html", page="oficinas",workshops=proximas())

@education.route('/aulas/<int:wid>')
def workshop_page(wid):
    w=db().execute("""SELECT w.*,(SELECT COUNT(*) FROM workshop_enrollments e WHERE e.workshop_id=w.id AND e.status IN ('confirmed','pending_payment')) booked FROM workshops w WHERE id=?""",(wid,)).fetchone()
    u=current_user()
    mine=db().execute("SELECT status FROM workshop_enrollments WHERE workshop_id=? AND user_id=? AND status!='cancelled'",(wid,u['id'])).fetchone() if u else None
    if not w or (w['status'] not in ('planned','open','full','completed') and not mine and not (u and u['role']=='admin')): abort(404)
    outras=sorted((x for x in proximas() if x['id']!=wid),key=lambda x:(x['project']!=w['project'],x['starts_at']))[:6]
    return render_template("portal.html", page="aula",w=w,mine=mine,outras=outras)

@education.route('/oficina/<int:wid>/solicitar',methods=['POST'])
@login_required
def request_enrollment(wid):
    conn=db(); u=current_user(); conn.execute('BEGIN IMMEDIATE')
    w=conn.execute("SELECT * FROM workshops WHERE id=? AND status='open'",(wid,)).fetchone()
    if not w: conn.rollback(); flash('Oficina indisponível.','error'); return redirect(url_for('education.workshops'))
    count=conn.execute("SELECT COUNT(*) FROM workshop_enrollments WHERE workshop_id=? AND status IN ('confirmed','pending_payment')",(wid,)).fetchone()[0]
    if count>=w['capacity']: conn.rollback(); flash('Não há vagas disponíveis.','error'); return redirect(url_for('education.workshops'))
    old=conn.execute('SELECT status FROM workshop_enrollments WHERE workshop_id=? AND user_id=?',(wid,u['id'])).fetchone()
    if old and old['status'] in ('confirmed','pending_payment'): conn.rollback(); flash('Você já solicitou ou confirmou esta oficina.','info'); return redirect(url_for('education.my_participations'))
    conn.execute("INSERT INTO workshop_enrollments(workshop_id,user_id,status,created_at) VALUES(?,?,'pending_payment',?) ON CONFLICT(workshop_id,user_id) DO UPDATE SET status='pending_payment',created_at=excluded.created_at",(wid,u['id'],now())); conn.commit()
    flash('Solicitação registrada. A confirmação depende da validação manual do pagamento ou dos créditos.','success'); return redirect(url_for('education.my_participations'))

@education.route('/comprar-creditos',methods=['POST'])
@login_required
def buy_credits():
    kind=request.form.get('package_type'); settings={r['key']:r['value'] for r in db().execute('SELECT * FROM portal_settings')}
    if kind=='single': credits,price=1,int(settings['workshop_single_price_cents'])
    elif kind=='pack4': credits,price=4,int(settings['workshop_pack_price_cents'])
    else: abort(400)
    db().execute('INSERT INTO purchase_requests(user_id,package_type,credits,amount_cents,created_at) VALUES(?,?,?,?,?)',(current_user()['id'],kind,credits,price,now())); db().commit()
    flash('Pedido registrado. Realize o pagamento conforme as instruções e aguarde a confirmação da equipe.','success'); return redirect(url_for('education.my_participations'))

@education.route('/minhas-participacoes')
@login_required
def my_participations():
    uid=current_user()['id']; conn=db()
    credit=conn.execute('SELECT balance FROM student_credits WHERE user_id=?',(uid,)).fetchone()
    enrollments=conn.execute('SELECT e.*,w.title,w.starts_at,w.duration_minutes,w.meeting_url,w.status workshop_status,w.materials FROM workshop_enrollments e JOIN workshops w ON w.id=e.workshop_id WHERE e.user_id=? ORDER BY w.starts_at DESC',(uid,)).fetchall()
    purchases=conn.execute('SELECT * FROM purchase_requests WHERE user_id=? ORDER BY created_at DESC',(uid,)).fetchall()
    ledger=conn.execute('SELECT * FROM credit_ledger WHERE user_id=? ORDER BY created_at DESC',(uid,)).fetchall()
    settings={r['key']:r['value'] for r in conn.execute('SELECT * FROM portal_settings')}
    available=conn.execute("""SELECT w.*,(SELECT COUNT(*) FROM workshop_enrollments x WHERE x.workshop_id=w.id AND x.status IN ('confirmed','pending_payment')) booked FROM workshops w
        WHERE w.status='open' AND w.id NOT IN (SELECT workshop_id FROM workshop_enrollments WHERE user_id=? AND status IN ('confirmed','pending_payment')) ORDER BY w.starts_at""",(uid,)).fetchall()
    limite=(datetime.now()-timedelta(hours=6)).isoformat(timespec='minutes')
    proxima=min((x for x in enrollments if x['status']=='confirmed' and x['workshop_status'] not in ('completed','cancelled') and x['starts_at']>=limite),key=lambda x:x['starts_at'],default=None)
    return render_template("portal.html", page="minhas_participacoes",proxima=proxima,calendario=proximas(),credit=credit,enrollments=enrollments,purchases=purchases,ledger=ledger,settings=settings,available=available)

@education.route('/desenvolvimento-particular',methods=['GET','POST'])
@login_required
def private_project():
    if request.method=='POST':
        title=request.form.get('title','').strip(); description=request.form.get('description','').strip()
        if not title or not description: flash('Preencha o nome e a descrição da ideia.','error')
        else:
            db().execute('INSERT INTO private_project_requests(user_id,title,description,desired_outcome,created_at,updated_at) VALUES(?,?,?,?,?,?)',(current_user()['id'],title,description,request.form.get('desired_outcome','').strip(),now(),now())); db().commit()
            flash('Solicitação enviada para análise.','success'); return redirect(url_for('education.private_project'))
    mine=db().execute('SELECT * FROM private_project_requests WHERE user_id=? ORDER BY created_at DESC',(current_user()['id'],)).fetchall()
    return render_template("portal.html", page="desenvolvimento_particular",mine=mine)

@education.route('/admin/educacao/oficina/<int:wid>',methods=['GET','POST'])
@admin_required
def edit_workshop(wid):
    conn=db(); w=conn.execute('SELECT * FROM workshops WHERE id=?',(wid,)).fetchone()
    if not w: abort(404)
    if request.method=='POST':
        duration=int(request.form.get('duration','180')); cap=int(request.form.get('capacity','5'))
        occupied=conn.execute("SELECT COUNT(*) FROM workshop_enrollments WHERE workshop_id=? AND status IN ('confirmed','pending_payment')",(wid,)).fetchone()[0]
        if duration<1 or duration>180 or cap<1 or cap>5 or cap<occupied or not request.form.get('title','').strip() or not request.form.get('starts_at'):
            flash('Confira os campos. A duração máxima é 180 minutos, a capacidade máxima é 5 e ela não pode ficar abaixo das inscrições existentes.','error')
        else:
            try: imagem=salvar_capa() or request.form.get('image_url','')
            except ValueError as exc: flash(str(exc),'error'); return redirect(url_for('education.edit_workshop',wid=wid))
            conn.execute('UPDATE workshops SET title=?,description=?,project=?,image_url=?,starts_at=?,duration_minutes=?,capacity=?,objective=?,topics=?,materials=?,meeting_url=? WHERE id=?',(request.form.get('title','').strip(),request.form.get('description',''),request.form.get('project',''),imagem,request.form.get('starts_at',''),duration,cap,request.form.get('objective',''),request.form.get('topics',''),request.form.get('materials',''),request.form.get('meeting_url',''),wid)); conn.commit(); flash('Oficina atualizada.','success'); return redirect(url_for('education.education_admin'))
    return render_template("admin.html", page="editar",w=w,arquivos=arquivos_da_oficina(wid))

@education.route('/admin/educacao',methods=['GET','POST'])
@admin_required
def education_admin():
    conn=db(); aid=current_user()['id']
    if request.method=='POST':
        action=request.form.get('action')
        try:
            if action=='workshop':
                duration=int(request.form.get('duration','180')); cap=int(request.form.get('capacity','5'))
                if duration<1 or duration>180 or cap<1 or cap>5 or not request.form.get('title','').strip() or not request.form.get('starts_at'): raise ValueError('Confira título, data, duração (máximo 3 horas) e capacidade (máximo 5).')
                conn.execute('INSERT INTO workshops(title,description,project,image_url,starts_at,duration_minutes,capacity,objective,topics,materials,meeting_url,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(request.form['title'].strip(),request.form.get('description',''),request.form.get('project',''),salvar_capa() or request.form.get('image_url',''),request.form['starts_at'],duration,cap,request.form.get('objective',''),request.form.get('topics',''),request.form.get('materials',''),request.form.get('meeting_url','').strip() or 'https://meet.jit.si/leanttro-'+secrets.token_hex(6),request.form.get('status','open'),now())); conn.commit(); flash('Oficina cadastrada.','success')
            elif action=='purchase':
                pid=int(request.form['id']); conn.execute('BEGIN IMMEDIATE'); p=conn.execute("SELECT * FROM purchase_requests WHERE id=? AND status='pending'",(pid,)).fetchone()
                if p and request.form.get('decision')=='confirm':
                    conn.execute('INSERT INTO student_credits(user_id,balance,updated_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET balance=balance+excluded.balance,updated_at=excluded.updated_at',(p['user_id'],p['credits'],now()))
                    conn.execute('INSERT INTO credit_ledger(user_id,amount,description,reference_type,reference_id,created_at,admin_id) VALUES(?,?,?,?,?,?,?)',(p['user_id'],p['credits'],'Compra confirmada: '+p['package_type'],'purchase',pid,now(),aid)); conn.execute("UPDATE purchase_requests SET status='confirmed',confirmed_at=?,admin_id=? WHERE id=?",(now(),aid,pid)); conn.commit(); flash('Pagamento confirmado; créditos liberados.','success')
                elif p: conn.execute("UPDATE purchase_requests SET status='rejected',admin_id=? WHERE id=?",(aid,pid)); conn.commit(); flash('Pedido recusado.','info')
                else: conn.rollback()
            elif action=='enrollment':
                eid=int(request.form['id']); conn.execute('BEGIN IMMEDIATE'); e=conn.execute("SELECT * FROM workshop_enrollments WHERE id=? AND status='pending_payment'",(eid,)).fetchone()
                if e and request.form.get('decision') in ('confirm','confirm_paid'):
                    w=conn.execute('SELECT * FROM workshops WHERE id=?',(e['workshop_id'],)).fetchone(); n=conn.execute("SELECT COUNT(*) FROM workshop_enrollments WHERE workshop_id=? AND status='confirmed'",(e['workshop_id'],)).fetchone()[0]; c=conn.execute('SELECT balance FROM student_credits WHERE user_id=?',(e['user_id'],)).fetchone()
                    if n>=w['capacity']: raise ValueError('Não há vaga disponível.')
                    if request.form.get('decision')=='confirm':
                        if not c or c['balance']<1: raise ValueError('Aluno sem crédito disponível. Use confirmação por pagamento se o recebimento já foi verificado.')
                        conn.execute('UPDATE student_credits SET balance=balance-1,updated_at=? WHERE user_id=?',(now(),e['user_id']))
                        conn.execute('INSERT INTO credit_ledger(user_id,amount,description,reference_type,reference_id,created_at,admin_id) VALUES(?,?,?,?,?,?,?)',(e['user_id'],-1,'Inscrição: '+w['title'],'enrollment',eid,now(),aid))
                    conn.execute("UPDATE workshop_enrollments SET status='confirmed',confirmed_at=? WHERE id=?",(now(),eid)); conn.commit()
                    flash('Inscrição confirmada e um crédito utilizado.' if request.form.get('decision')=='confirm' else 'Inscrição confirmada após conferência do pagamento.','success')
                elif e: conn.execute("UPDATE workshop_enrollments SET status='cancelled' WHERE id=?",(eid,)); conn.commit(); flash('Solicitação cancelada.','info')
                else: conn.rollback()
            elif action=='adjust':
                email=request.form.get('email','').lower().strip(); amount=int(request.form.get('amount','0')); u=conn.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone(); desc=request.form.get('description','Ajuste administrativo').strip()
                if not u or amount==0: raise ValueError('Informe um aluno e uma quantidade diferente de zero.')
                conn.execute('BEGIN IMMEDIATE'); c=conn.execute('SELECT balance FROM student_credits WHERE user_id=?',(u['id'],)).fetchone()
                if not c or c['balance']+amount<0: raise ValueError('A retirada excede o saldo disponível.')
                conn.execute('UPDATE student_credits SET balance=balance+?,updated_at=? WHERE user_id=?',(amount,now(),u['id'])); conn.execute('INSERT INTO credit_ledger(user_id,amount,description,created_at,admin_id) VALUES(?,?,?,?,?)',(u['id'],amount,desc,now(),aid)); conn.commit(); flash('Créditos ajustados.','success')
            elif action=='status':
                status=request.form.get('status'); wid=int(request.form['id'])
                if status not in ('planned','open','full','completed','cancelled'): raise ValueError('Status inválido.')
                conn.execute('UPDATE workshops SET status=? WHERE id=?',(status,wid)); conn.commit(); flash('Status atualizado.','success')
            elif action=='settings':
                single=round(float(request.form.get('single','50').replace(',','.'))*100); pack=round(float(request.form.get('pack','120').replace(',','.'))*100)
                if single<0 or pack<0: raise ValueError('Preços inválidos.')
                values={'workshop_single_price_cents':str(single),'workshop_pack_price_cents':str(pack),'payment_instructions':request.form.get('instructions','').strip()}
                for k,v in values.items(): conn.execute('INSERT INTO portal_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,v))
                conn.commit(); flash('Preços e instruções atualizados.','success')
            elif action=='content':
                conn.execute('INSERT INTO contents(title,summary,body,url,access_level,created_at) VALUES(?,?,?,?,?,?)',(request.form.get('title',''),request.form.get('summary',''),request.form.get('body',''),request.form.get('url',''),request.form.get('access_level','public'),now())); conn.commit(); flash('Material publicado.','success')
            elif action=='private':
                rid=int(request.form['id']); status=request.form.get('status')
                if status not in ('reviewing','contacted','approved','rejected'): raise ValueError('Status inválido.')
                conn.execute('UPDATE private_project_requests SET status=?,admin_note=?,updated_at=? WHERE id=?',(status,request.form.get('note',''),now(),rid)); conn.commit(); flash('Solicitação atualizada.','success')
        except Exception as exc:
            conn.rollback(); flash(str(exc) or 'Não foi possível concluir a operação.','error')
        return redirect(url_for('education.education_admin'))
    workshops=conn.execute("SELECT w.*,(SELECT COUNT(*) FROM workshop_enrollments e WHERE e.workshop_id=w.id AND e.status IN ('confirmed','pending_payment')) booked FROM workshops w ORDER BY starts_at DESC").fetchall()
    enrollments=conn.execute("SELECT e.*,u.name,u.email,w.title workshop_title FROM workshop_enrollments e JOIN users u ON u.id=e.user_id JOIN workshops w ON w.id=e.workshop_id WHERE e.status='pending_payment' ORDER BY e.created_at").fetchall()
    purchases=conn.execute("SELECT p.*,u.name,u.email FROM purchase_requests p JOIN users u ON u.id=p.user_id WHERE p.status='pending' ORDER BY p.created_at").fetchall()
    users=conn.execute('SELECT u.name,u.email,COALESCE(c.balance,0) balance FROM users u LEFT JOIN student_credits c ON c.user_id=u.id ORDER BY u.name').fetchall()
    ledger=conn.execute('SELECT l.*,u.name,u.email FROM credit_ledger l JOIN users u ON u.id=l.user_id ORDER BY l.created_at DESC LIMIT 50').fetchall()
    private=conn.execute('SELECT r.*,u.name,u.email FROM private_project_requests r JOIN users u ON u.id=r.user_id ORDER BY r.created_at DESC').fetchall()
    attendees=conn.execute("SELECT e.*,u.name,u.email,w.title workshop_title FROM workshop_enrollments e JOIN users u ON u.id=e.user_id JOIN workshops w ON w.id=e.workshop_id WHERE e.status='confirmed' ORDER BY w.starts_at DESC").fetchall()
    settings={r['key']:r['value'] for r in conn.execute('SELECT * FROM portal_settings')}; contents=conn.execute('SELECT * FROM contents ORDER BY created_at DESC LIMIT 20').fetchall()
    return render_template("admin.html", page="painel",workshops=workshops,enrollments=enrollments,purchases=purchases,users=users,ledger=ledger,private=private,attendees=attendees,settings=settings,contents=contents)

app.register_blueprint(education)
with app.app_context(): init_education_db()
