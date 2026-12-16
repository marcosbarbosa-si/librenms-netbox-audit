"""Teste sem rede com um enlace fictício."""
from pathlib import Path
from tempfile import TemporaryDirectory
from argparse import Namespace
import os
import csv
import gerar_cabos as cabos
import lldp_leitura as coleta

def testar():
    dev = [{'device_id': 1, 'sysName': 'acesso'}, {'device_id': 2, 'sysName': 'core'}]
    portas = [{'device_id': i, 'port_id': i, 'ifName': nome} for i, nome in
              [(1, 'GigabitEthernet1/0/48'), (2, 'Ten-GigabitEthernet1/0/2')]]
    links = [dict(local_device_id=a, local_port_id=a, remote_device_id=b,
                  remote_port_id=b, active=1, protocol='lldp') for a,b in [(1,2),(2,1)]]
    pasta = coleta.salvar(dev, portas, links)
    cabos.BASE = Path.cwd()
    ref = Path('referencia.csv')
    cad = Path('cadastrados.csv')
    ref.write_text(','.join(cabos.INFO)+'\n', encoding='utf-8')
    cad.write_text(','.join(cabos.CAB)+'\n', encoding='utf-8')
    for etapa, arquivo in enumerate(['03-pendencias','01-cabos-externos','04-ja-cadastrados']):
        destino = Path(str(etapa))
        cabos.gerar(Namespace(pasta=pasta, saida=destino, existentes=[]))
        with (destino/(arquivo+'.csv')).open(encoding='utf-8-sig') as f:
            assert len(list(csv.DictReader(f))) == 1
        lote = destino/'00-todos-candidatos.csv'
        assert len(lote.read_text(encoding='utf-8-sig').splitlines()) == (2 if etapa == 1 else 1)
        if etapa == 0:
            with ref.open('a', encoding='utf-8') as f:
                f.write('acesso,GigabitEthernet1/0/48,core,Ten-GigabitEthernet1/0/2,externo\n')
        if etapa == 1:
            cad.write_bytes(lote.read_bytes())
    print('OK: pendente, aprovado e já cadastrado.')

if __name__ == '__main__':
    origem = Path.cwd()
    with TemporaryDirectory() as tmp:
        try:
            os.chdir(tmp)
            testar()
        finally:
            os.chdir(origem)

