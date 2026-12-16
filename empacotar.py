"""Empacota apenas o código Python, sem dados de inventário."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

if __name__ == '__main__':
    with ZipFile('lldp_netbox.pyz', 'w', ZIP_DEFLATED) as z:
        for nome in ('__main__.py', 'auditoria.py', 'inventario.py', 'gerar_cabos.py', 'lldp_leitura.py'):
            z.write(Path(__file__).with_name(nome), nome)

