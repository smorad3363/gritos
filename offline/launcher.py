import os, ssl, sys, ipaddress, datetime, uuid, re
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BASE=Path(__file__).resolve().parent
def certificate(host):
    from cryptography import x509
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    tls=BASE/'tls'; tls.mkdir(exist_ok=True,mode=0o700)
    ca_p=tls/'ca.key'; ca_c=tls/'ca.crt'
    now=datetime.datetime.now(datetime.timezone.utc)
    if ca_p.exists() and ca_c.exists():
        ca=serialization.load_pem_private_key(ca_p.read_bytes(),None)
        issuer=x509.load_pem_x509_certificate(ca_c.read_bytes())
    else:
        ca=ec.generate_private_key(ec.SECP256R1())
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Local server CA "+host)])
        issuer=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=5)).not_valid_after(now+datetime.timedelta(days=3650)).add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True).add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,data_encipherment=False,key_agreement=False,key_cert_sign=True,crl_sign=True,encipher_only=False,decipher_only=False),critical=True).sign(ca,hashes.SHA256()))
        ca_p.write_bytes(ca.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        ca_p.chmod(0o600); ca_c.write_bytes(issuer.public_bytes(serialization.Encoding.PEM))
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,host)])
    try: san=x509.IPAddress(ipaddress.ip_address(host))
    except ValueError: san=x509.DNSName(host)
    leaf=(x509.CertificateBuilder().subject_name(name).issuer_name(issuer.subject).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=5)).not_valid_after(now+datetime.timedelta(days=365)).add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True).add_extension(x509.SubjectAlternativeName([san]),critical=False).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False).sign(ca,hashes.SHA256()))
    (tls/'server.key').write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (tls/'server.crt').write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    (tls/'server.key').chmod(0o600)
    (BASE/'ca.crt').write_bytes(ca_c.read_bytes())

def configure_original():
    marker='GRITOS_OFFLINE_NAMESPACE_7db6378e'
    f=BASE/'namespace'
    if not f.exists(): f.write_text(str(uuid.uuid4())+'/gritos')
    value=f.read_text().strip()
    assets=list((BASE/'app'/'assets').glob('*.js'))
    found=0
    for p in assets:
        b=p.read_bytes()
        if marker.encode() in b:
            p.write_bytes(b.replace(marker.encode(),value.encode())); found+=1
    if not found: raise RuntimeError('Application namespace marker not found')
    sw=BASE/'app'/'sw.js'
    sw.write_text(re.sub(r'gritos-shell-v[0-9a-f]{12}', 'gritos-shell-v'+uuid.uuid4().hex[:12],sw.read_text()))

if len(sys.argv)>1 and sys.argv[1]=='prepare':
    certificate(sys.argv[2])
    if sys.argv[3]=='original': configure_original()
    sys.exit(0)

mode,host,port=sys.argv[1],sys.argv[2],int(sys.argv[3])
if mode=='private':
    os.environ['CHAT_DATA']=str(BASE/'data')
    os.environ['CHAT_HOST']=host+(':'+str(port) if port!=443 else '')
    sys.path.insert(0,str(BASE/'app'))
    from server import Server,Handler
    server=Server(('0.0.0.0',port),Handler)
else:
    class Static(SimpleHTTPRequestHandler):
        def __init__(self,*args,**kwargs): super().__init__(*args,directory=str(BASE/'app'),**kwargs)
        def log_message(self,*args): pass
        def end_headers(self):
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            super().end_headers()
    server=ThreadingHTTPServer(('0.0.0.0',port),Static)
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.minimum_version=ssl.TLSVersion.TLSv1_2
ctx.load_cert_chain(BASE/'tls/server.crt',BASE/'tls/server.key')
server.socket=ctx.wrap_socket(server.socket,server_side=True)
server.serve_forever()
