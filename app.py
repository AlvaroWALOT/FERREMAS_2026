from flask import Flask, render_template, request,session, redirect, url_for, flash, jsonify
import json
from datetime import datetime, timedelta
import smtplib
from email.message import EmailMessage
import os
from config import Config
from models import db, Producto, Precio, CompraHistorial, Usuario
from api.products import products_api
from services.currency import obtener_tipo_cambio
from sqlalchemy import text
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__, instance_path=os.path.join(os.path.dirname(__file__), 'instance'))
app.secret_key = 'clave-secreta-ferremas'  # Puedes usar cualquier string aleatorio aquí

app.config.from_object(Config)

db.init_app(app)

# Registrar blueprint para API
app.register_blueprint(products_api, url_prefix='/api/products')

with app.app_context():
    db.create_all()


def ensure_compra_historial_schema():
    # Lightweight migration for existing SQLite table when using db.create_all().
    with db.engine.begin() as conn:
        table_exists = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='compra_historial'"))
        if not table_exists.fetchone():
            return

        columns_info = conn.execute(text("PRAGMA table_info(compra_historial)"))
        existing_columns = {row[1] for row in columns_info.fetchall()}

        if 'moneda' not in existing_columns:
            conn.execute(text("ALTER TABLE compra_historial ADD COLUMN moneda VARCHAR(10) NOT NULL DEFAULT 'CLP'"))
        if 'tasa_cambio' not in existing_columns:
            conn.execute(text("ALTER TABLE compra_historial ADD COLUMN tasa_cambio FLOAT NOT NULL DEFAULT 1.0"))
        if 'metodo_pago' not in existing_columns:
            conn.execute(text("ALTER TABLE compra_historial ADD COLUMN metodo_pago VARCHAR(20) NOT NULL DEFAULT 'Tarjeta'"))
        if 'estado_pago' not in existing_columns:
            conn.execute(text("ALTER TABLE compra_historial ADD COLUMN estado_pago VARCHAR(30) NOT NULL DEFAULT 'En Espera'"))


with app.app_context():
    ensure_compra_historial_schema()

DISCOUNT_CODE = 'FERREMAS'
DISCOUNT_PERCENT = 0.10
VALID_USERS = {
    'cliente': '1234'
}

DATOS_TRANSFERENCIA = {
    'nombre': 'Alvaro CASTRO',
    'rut': '20.099.314-4',
    'email': 'alvarocastro607@gmail.com',
    'tipo_cuenta': 'Cuenta Corriente',
    'numero_cuenta': '15841000915',
    'banco': 'Banco Falabella'
}

SMTP_CONFIG = {
    'host': 'smtp.gmail.com',
    'port': 587,
    'user': 'alvaro.castro@chepss.com',
    'from': 'alvaro.castro@chepss.com',
    'password': 'tupwblirabmukqjt',
    'use_tls': True
}


@app.context_processor
def inject_session_user():
    return {
        'usuario_logueado': session.get('usuario_logueado', False),
        'usuario_nombre': session.get('usuario_nombre', '')
    }


def enviar_correo_bienvenida(destinatario, usuario):
    smtp_host = SMTP_CONFIG['host']
    smtp_port = int(SMTP_CONFIG['port'])
    smtp_user = SMTP_CONFIG['user']
    smtp_password = SMTP_CONFIG['password']
    smtp_from = SMTP_CONFIG['from']
    smtp_use_tls = bool(SMTP_CONFIG['use_tls'])

    mensaje = EmailMessage()
    mensaje['Subject'] = 'Bienvenido a FERREMAS'
    mensaje['From'] = smtp_from
    mensaje['To'] = destinatario
    mensaje.set_content(
        f"Hola {usuario},\n\n"
        "Tu cuenta en FERREMAS fue creada correctamente.\n"
        "Felicitaciones y gracias por registrarte con nosotros.\n\n"
        "Equipo FERREMAS"
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            if smtp_use_tls:
                server.starttls()
            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)
            server.send_message(mensaje)
        return True
    except Exception:
        return False


def calcular_resumen_carrito(carrito):
    if not carrito:
        return [], 0, 0, 0

    producto_ids = [int(pid) for pid in carrito.keys()]
    productos = Producto.query.filter(Producto.id.in_(producto_ids)).all()

    subtotal = 0
    for producto in productos:
        precio = producto.precios[0].valor if producto.precios else 0
        cantidad = carrito.get(str(producto.id), 0)
        subtotal += precio * cantidad

    descuento = 0
    if session.get('usuario_logueado') and session.get('codigo_descuento_aplicado') == DISCOUNT_CODE:
        descuento = int(subtotal * DISCOUNT_PERCENT)

    total = int(subtotal - descuento)
    return productos, int(subtotal), descuento, total


def convertir_desde_clp(monto_clp, moneda, tasa_cambio):
    if moneda == 'CLP' or not tasa_cambio:
        return int(monto_clp)
    return round(float(monto_clp) / float(tasa_cambio), 2)


def construir_items_comprados(productos, carrito):
    items = []
    for producto in productos:
        cantidad = carrito.get(str(producto.id), 0)
        precio = int(producto.precios[0].valor) if producto.precios else 0

        if cantidad > 0:
            items.append({
                'producto_id': producto.id,
                'nombre': producto.nombre,
                'cantidad': cantidad,
                'precio_unitario': precio,
                'subtotal': int(precio * cantidad)
            })

    return items

@app.route("/")
def index():
    productos_destacados = Producto.query.filter_by(destacado=True).limit(4).all()
    return render_template("index.html", productos=productos_destacados)


@app.route("/contact", methods=["GET", "POST"])
def contact():
    mensaje = None
    if request.method == "POST":
        nombre = request.form["nombre"]
        email = request.form["email"]
        contenido = request.form["mensaje"]

        # Aquí iría el guardado en DB o envío de correo

        mensaje = "¡Gracias por contactarnos, te responderemos pronto!"
    
    return render_template("contact.html", mensaje=mensaje)

@app.route('/tienda')
def tienda():
    moneda = request.args.get('moneda', 'CLP')
    tasa = 1

    if moneda != 'CLP':
        tasa_api = obtener_tipo_cambio(moneda)
        if tasa_api:
            tasa = tasa_api

    categoria = request.args.get('categoria')
    if categoria:
        productos = Producto.query.filter_by(categoria=categoria).all()
    else:
        productos = Producto.query.all()

    categorias = db.session.query(Producto.categoria).distinct().all()
    categorias = [c[0] for c in categorias if c[0]]

    session['moneda_seleccionada'] = moneda
    session['tasa_moneda'] = float(tasa)

    return render_template(
        'tienda.html',
        productos=productos,
        categorias=categorias,
        categoria_seleccionada=categoria,
        moneda=moneda,
        tasa=tasa
    )




@app.route('/agregar_al_carrito/<int:producto_id>', methods=['POST'])
def agregar_al_carrito(producto_id):
    cantidad_solicitada = int(request.form.get('cantidad', 1))
    producto = Producto.query.get_or_404(producto_id)

    carrito = session.get('carrito', {})
    cantidad_actual = carrito.get(str(producto_id), 0)

    stock_disponible = producto.stock - cantidad_actual
    if stock_disponible <= 0:
        return jsonify({
            "success": False,
            "mensaje": f"No hay stock disponible para '{producto.nombre}'."
        })

    cantidad_a_agregar = min(cantidad_solicitada, stock_disponible)
    carrito[str(producto_id)] = cantidad_actual + cantidad_a_agregar
    session['carrito'] = carrito

    if cantidad_a_agregar < cantidad_solicitada:
        mensaje = f"Solo se agregaron {cantidad_a_agregar} unidades de '{producto.nombre}' por stock limitado."
    else:
        mensaje = f"Producto '{producto.nombre}' agregado al carrito."

    return jsonify({
        "success": True,
        "mensaje": mensaje
    })





@app.route('/carrito')
def ver_carrito():
    raw_carrito = session.get('carrito', {})
    carrito = {int(k): v for k, v in raw_carrito.items()}  # convierte claves a enteros

    productos, subtotal, descuento, total = calcular_resumen_carrito(raw_carrito)

    return render_template(
        'carrito.html',
        productos=productos,
        carrito=carrito,
        subtotal=subtotal,
        descuento=descuento,
        total=total,
        usuario_logueado=session.get('usuario_logueado', False),
        usuario_nombre=session.get('usuario_nombre', ''),
        codigo_descuento_aplicado=session.get('codigo_descuento_aplicado')
    )


@app.route('/login', methods=['POST'])
def login():
    usuario = request.form.get('usuario', '').strip().lower()
    password = request.form.get('password', '').strip()

    usuario_db = Usuario.query.filter(
        (Usuario.username == usuario) | (Usuario.email == usuario)
    ).first()

    if usuario_db and check_password_hash(usuario_db.password_hash, password):
        session['usuario_logueado'] = True
        session['usuario_nombre'] = usuario_db.username
        flash('Sesion iniciada correctamente.', 'success')
        return redirect(url_for('ver_carrito'))

    if usuario in VALID_USERS and VALID_USERS[usuario] == password:
        session['usuario_logueado'] = True
        session['usuario_nombre'] = usuario
        flash('Sesion iniciada correctamente.', 'success')
    else:
        flash('Credenciales invalidas.', 'danger')

    return redirect(url_for('ver_carrito'))


@app.route('/registro', methods=['GET', 'POST'])
def registro():
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '').strip()

        if not username or not email or not password:
            flash('Todos los campos son obligatorios.', 'warning')
            return redirect(url_for('registro'))

        if len(password) < 6:
            flash('La contrasena debe tener al menos 6 caracteres.', 'warning')
            return redirect(url_for('registro'))

        if Usuario.query.filter((Usuario.username == username) | (Usuario.email == email)).first():
            flash('El usuario o correo ya esta registrado.', 'danger')
            return redirect(url_for('registro'))

        nuevo_usuario = Usuario(
            username=username,
            email=email,
            password_hash=generate_password_hash(password)
        )
        db.session.add(nuevo_usuario)
        db.session.commit()

        correo_enviado = enviar_correo_bienvenida(email, username)

        if correo_enviado:
            flash('Cuenta creada correctamente. Te enviamos un correo de felicitaciones.', 'success')
        else:
            flash('Cuenta creada correctamente. No se pudo enviar el correo (SMTP no configurado).', 'info')

        return redirect(url_for('ver_carrito'))

    return render_template('registro.html')


@app.route('/logout', methods=['POST'])
def logout():
    session.pop('usuario_logueado', None)
    session.pop('usuario_nombre', None)
    session.pop('codigo_descuento_aplicado', None)
    flash('Sesion cerrada.', 'info')
    return redirect(url_for('ver_carrito'))


@app.route('/aplicar_descuento', methods=['POST'])
def aplicar_descuento():
    if not session.get('usuario_logueado'):
        flash('Debes iniciar sesion para aplicar descuentos.', 'warning')
        return redirect(url_for('ver_carrito'))

    codigo = request.form.get('codigo_descuento', '').strip().upper()
    if codigo == DISCOUNT_CODE:
        session['codigo_descuento_aplicado'] = DISCOUNT_CODE
        flash('Codigo FERREMAS aplicado: 10% de descuento.', 'success')
    else:
        session.pop('codigo_descuento_aplicado', None)
        flash('Codigo de descuento invalido.', 'danger')

    return redirect(url_for('ver_carrito'))


@app.route('/mi-perfil')
def mi_perfil():
    if not session.get('usuario_logueado'):
        flash('Debes iniciar sesion para ver tu perfil.', 'warning')
        return redirect(url_for('ver_carrito'))

    usuario = session.get('usuario_nombre')

    # Automatic expiration for pending transfer orders older than 1 hour.
    limite = datetime.utcnow() - timedelta(hours=1)
    CompraHistorial.query.filter(
        CompraHistorial.usuario == usuario,
        CompraHistorial.metodo_pago == 'Transferencia',
        CompraHistorial.estado_pago == 'En Espera',
        CompraHistorial.fecha < limite
    ).update({'estado_pago': 'Rechazado'}, synchronize_session=False)
    db.session.commit()

    compras_db = CompraHistorial.query.filter_by(usuario=usuario).order_by(CompraHistorial.fecha.desc()).all()

    compras = []
    for compra in compras_db:
        try:
            items = json.loads(compra.detalle_items)
        except json.JSONDecodeError:
            items = []

        compras.append({
            'id': compra.id,
            'buy_order': compra.buy_order,
            'fecha': compra.fecha,
            'metodo_pago': compra.metodo_pago,
            'estado_pago': compra.estado_pago,
            'moneda': compra.moneda,
            'tasa_cambio': compra.tasa_cambio,
            'subtotal': convertir_desde_clp(compra.subtotal, compra.moneda, compra.tasa_cambio),
            'descuento': convertir_desde_clp(compra.descuento, compra.moneda, compra.tasa_cambio),
            'total': convertir_desde_clp(compra.total, compra.moneda, compra.tasa_cambio),
            'detalle_items': [
                {
                    'nombre': item.get('nombre'),
                    'cantidad': item.get('cantidad', 0),
                    'precio_unitario': convertir_desde_clp(item.get('precio_unitario', 0), compra.moneda, compra.tasa_cambio),
                    'subtotal': convertir_desde_clp(item.get('subtotal', 0), compra.moneda, compra.tasa_cambio)
                }
                for item in items
            ]
        })

    return render_template('perfil.html', compras=compras)


@app.route('/aprobar-transferencia/<int:compra_id>', methods=['POST'])
def aprobar_transferencia(compra_id):
    if not session.get('usuario_logueado'):
        flash('Debes iniciar sesion para gestionar pagos.', 'warning')
        return redirect(url_for('ver_carrito'))

    usuario = session.get('usuario_nombre')
    compra = CompraHistorial.query.filter_by(id=compra_id, usuario=usuario).first()

    if not compra:
        flash('No se encontro la compra solicitada.', 'danger')
        return redirect(url_for('mi_perfil'))

    if compra.metodo_pago != 'Transferencia':
        flash('Solo las transferencias se pueden aprobar manualmente.', 'warning')
        return redirect(url_for('mi_perfil'))

    if compra.estado_pago == 'Aprobado':
        flash('Esta transferencia ya estaba aprobada.', 'info')
        return redirect(url_for('mi_perfil'))

    try:
        items = json.loads(compra.detalle_items)
    except json.JSONDecodeError:
        flash('No se pudo leer el detalle de la compra para descontar stock.', 'danger')
        return redirect(url_for('mi_perfil'))

    ajustes = []
    for item in items:
        producto_id = item.get('producto_id')
        cantidad = int(item.get('cantidad', 0))

        if not producto_id or cantidad <= 0:
            continue

        producto = Producto.query.get(producto_id)
        if not producto:
            flash(f'No se encontro el producto ID {producto_id} para actualizar stock.', 'danger')
            return redirect(url_for('mi_perfil'))

        if producto.stock < cantidad:
            flash(f'Stock insuficiente para {producto.nombre}. Disponible: {producto.stock}, requerido: {cantidad}.', 'warning')
            return redirect(url_for('mi_perfil'))

        ajustes.append((producto, cantidad))

    for producto, cantidad in ajustes:
        producto.stock -= cantidad

    compra.estado_pago = 'Aprobado'
    db.session.commit()
    flash('Transferencia marcada como aprobada.', 'success')
    return redirect(url_for('mi_perfil'))



@app.route('/eliminar/<int:producto_id>', methods=['POST'])
def eliminar_del_carrito(producto_id):
    carrito = session.get('carrito', {})
    producto_id_str = str(producto_id)

    if producto_id_str in carrito:
        if carrito[producto_id_str] > 1:
            carrito[producto_id_str] -= 1
        else:
            del carrito[producto_id_str]

    session['carrito'] = carrito
    return redirect(url_for('ver_carrito'))


@app.route('/remover/<int:producto_id>', methods=['POST'])
def remover_producto(producto_id):
    carrito = session.get('carrito', {})
    producto_id_str = str(producto_id)

    if producto_id_str in carrito:
        del carrito[producto_id_str]

    session['carrito'] = carrito
    return redirect(url_for('ver_carrito'))


@app.route('/vaciar', methods=['POST'])
def vaciar_carrito():
    session.pop('carrito', None)
    return redirect(url_for('ver_carrito'))

@app.route('/sumar/<int:producto_id>', methods=['POST'])
def sumar_producto(producto_id):
    carrito = session.get('carrito', {})
    producto_id_str = str(producto_id)
    if producto_id_str in carrito:
        carrito[producto_id_str] += 1
    else:
        carrito[producto_id_str] = 1
    session['carrito'] = carrito
    return redirect(url_for('ver_carrito'))

# Api Transbank



from transbank_config import crear_transaccion
import random

@app.route('/pagar', methods=['POST'])
def pagar():
    carrito = session.get('carrito', {})
    _, subtotal, descuento, total = calcular_resumen_carrito(carrito)
    producto_ids = [int(pid) for pid in carrito.keys()] if carrito else []
    productos = Producto.query.filter(Producto.id.in_(producto_ids)).all() if producto_ids else []

    if total <= 0:
        flash("No puedes pagar un carrito vacío o sin precios válidos", "warning")
        return redirect(url_for('ver_carrito'))

    metodo_pago = request.form.get('metodo_pago', 'tarjeta').strip().lower()
    moneda_compra = session.get('moneda_seleccionada', 'CLP')
    tasa_compra = float(session.get('tasa_moneda', 1.0))

    if metodo_pago == 'transferencia':
        total_moneda = convertir_desde_clp(total, moneda_compra, tasa_compra)
        subtotal_moneda = convertir_desde_clp(subtotal, moneda_compra, tasa_compra)
        descuento_moneda = convertir_desde_clp(descuento, moneda_compra, tasa_compra)
        referencia = f"TRF-{random.randint(100000, 999999)}"

        if session.get('usuario_logueado'):
            compra = CompraHistorial(
                usuario=session.get('usuario_nombre', ''),
                buy_order=referencia,
                metodo_pago='Transferencia',
                estado_pago='En Espera',
                moneda=moneda_compra,
                tasa_cambio=tasa_compra,
                subtotal=int(subtotal),
                descuento=int(descuento),
                total=int(total),
                detalle_items=json.dumps(construir_items_comprados(productos, carrito), ensure_ascii=False)
            )
            db.session.add(compra)
            db.session.commit()

        return render_template(
            'transferencia.html',
            datos=DATOS_TRANSFERENCIA,
            referencia=referencia,
            moneda=moneda_compra,
            subtotal=subtotal_moneda,
            descuento=descuento_moneda,
            total=total_moneda,
            total_clp=total
        )

    buy_order = str(random.randint(100000, 999999))
    return_url = url_for('confirmar_pago', _external=True)

    try:
        transaction = crear_transaccion()
        response = transaction.create(buy_order, buy_order, total, return_url)
        session['tbk_token'] = response['token']
        session['buy_order'] = buy_order
        session['moneda_compra'] = moneda_compra
        session['tasa_compra'] = tasa_compra
        return redirect(response['url'] + '?token_ws=' + response['token'])
    except Exception as e:
        flash(f"Ocurrió un error iniciando el pago: {str(e)}", "danger")
        return redirect(url_for('ver_carrito'))



@app.route('/confirmar_pago')
def confirmar_pago():
    token_ws = request.args.get('token_ws')

    if not token_ws:
        flash("Token de pago no recibido", "danger")
        return redirect(url_for('ver_carrito'))

    try:
        transaction = crear_transaccion()
        response = transaction.commit(token_ws)

        if response['status'] == 'AUTHORIZED':
            carrito = session.get('carrito', {})
            productos, subtotal, descuento, total = calcular_resumen_carrito(carrito)
            moneda_compra = session.get('moneda_compra', 'CLP')
            tasa_compra = float(session.get('tasa_compra', 1.0))
            estado_api = response.get('status', 'UNKNOWN')
            estado_pago = 'Aprobado' if estado_api == 'AUTHORIZED' else 'Rechazado'

            items_comprados = construir_items_comprados(productos, carrito)

            for producto in productos:
                cantidad = carrito.get(str(producto.id), 0)

                if cantidad > 0 and producto.stock >= cantidad:
                    producto.stock -= cantidad

            if session.get('usuario_logueado') and items_comprados:
                compra = CompraHistorial(
                    usuario=session.get('usuario_nombre', ''),
                    buy_order=response.get('buy_order') or session.get('buy_order', 'SIN-ORDEN'),
                    metodo_pago='Tarjeta',
                    estado_pago=estado_pago,
                    moneda=moneda_compra,
                    tasa_cambio=tasa_compra,
                    subtotal=int(subtotal),
                    descuento=int(descuento),
                    total=int(total),
                    detalle_items=json.dumps(items_comprados, ensure_ascii=False)
                )
                db.session.add(compra)


            db.session.commit()
            session.pop('carrito', None)  # Vacía el carrito después del pago
            session.pop('codigo_descuento_aplicado', None)
            session.pop('buy_order', None)
            session.pop('moneda_compra', None)
            session.pop('tasa_compra', None)

            return render_template("confirmacion.html", detalle=response)
        else:
            if session.get('usuario_logueado'):
                carrito = session.get('carrito', {})
                productos, subtotal, descuento, total = calcular_resumen_carrito(carrito)
                moneda_compra = session.get('moneda_compra', 'CLP')
                tasa_compra = float(session.get('tasa_compra', 1.0))
                items_comprados = construir_items_comprados(productos, carrito)

                if items_comprados:
                    compra = CompraHistorial(
                        usuario=session.get('usuario_nombre', ''),
                        buy_order=response.get('buy_order') or session.get('buy_order', 'SIN-ORDEN'),
                        metodo_pago='Tarjeta',
                        estado_pago='Rechazado',
                        moneda=moneda_compra,
                        tasa_cambio=tasa_compra,
                        subtotal=int(subtotal),
                        descuento=int(descuento),
                        total=int(total),
                        detalle_items=json.dumps(items_comprados, ensure_ascii=False)
                    )
                    db.session.add(compra)
                    db.session.commit()

            session.pop('buy_order', None)
            session.pop('moneda_compra', None)
            session.pop('tasa_compra', None)
            flash("El pago no fue autorizado", "danger")
            return redirect(url_for('ver_carrito'))

    except Exception as e:
        flash(f"Error al confirmar el pago: {str(e)}", "danger")
        return redirect(url_for('ver_carrito'))


# Stock

@app.route('/admin/stock', methods=['GET', 'POST'])
def administrar_stock():
    productos = Producto.query.all()

    if request.method == 'POST':
        for producto in productos:
            nuevo_stock = request.form.get(f'stock_{producto.id}')
            if nuevo_stock is not None:
                try:
                    producto.stock = int(nuevo_stock)
                except ValueError:
                    flash(f"Stock inválido para {producto.nombre}", "danger")
        db.session.commit()
        flash("Stock actualizado correctamente", "success")
        return redirect(url_for('administrar_stock'))

    return render_template('admin_stock.html', productos=productos)




if __name__ == '__main__':
    app.run(debug=True)