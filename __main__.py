"""Coleta LLDP e prepara CSVs locais para revisão. Nenhuma gravação via API."""
import argparse
import auditoria
import os
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from tempfile import TemporaryDirectory
from datetime import datetime
import lldp_leitura as coleta
import gerar_cabos as cabos

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--coleta',type=Path,help='Reprocessar uma pasta existente sem consultar a API.')
    p.add_argument('--existentes',action='append',type=Path,default=[],help='CSV adicional já importado no NetBox.')
    modo=p.add_mutually_exclusive_group()
    modo.add_argument('--netbox', metavar='HTTPS_URL', help='Auditar via GET contra o NetBox.')
    modo.add_argument('--comparar-csv', nargs='+', type=Path, help='Auditar contra lotes de cabos locais.')
    p.add_argument('--ca', type=Path, help='Certificado PEM da CA interna para o NetBox.')
    p.add_argument('--inventario', action='store_true', help='Acrescentar auditoria de inventário às duas APIs ao vivo.')
    p.add_argument('--testar-netbox', action='store_true', help='Testar somente leitura no NetBox sem coletar LibreNMS.')
    args=p.parse_args()
    if args.testar_netbox:
        if not args.netbox or args.coleta or args.existentes:
            p.error('Use --testar-netbox com --netbox URL e, se necessário, --ca certificado.pem.')
        auditoria.consultar(args.netbox, args.ca, completo=True, testar=True)
        return
    if args.inventario and (not args.netbox or args.coleta):
        p.error('--inventario exige --netbox e coleta ao vivo, sem --coleta.')
    extra = {} if args.inventario else None
    auditar=bool(args.netbox or args.comparar_csv)
    if args.ca and not args.netbox:
        p.error('--ca requer --netbox')
    if auditar and args.existentes:
        p.error('Use --comparar-csv ou --netbox sem --existentes.')
    os.umask(0o077)
    raiz=Path.cwd()
    prefixo='auditoria-lldp-' if auditar else 'resultado-lldp-'
    destino=raiz/(prefixo+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.zip')
    args.existentes=[f.resolve() for f in args.existentes]
    if args.coleta:
        args.coleta=args.coleta.resolve()
    with TemporaryDirectory() as tmp:
        base=Path(tmp)
        if args.coleta:
            args.pasta=args.coleta
        else:
            dev, pts, links=coleta.coletar(extra)
            args.pasta=coleta.salvar(dev,pts,links)
        if auditar:
            dados=auditoria.consultar(args.netbox,args.ca,args.inventario) if args.netbox else None
            args.saida=base/'auditoria'
            auditoria.auditar(args.pasta,args.saida,dados,args.comparar_csv)
            if args.inventario:
                import inventario
                inventario.comparar(dev,pts,extra,dados,args.saida)
            fonte='NetBox via GET' if args.netbox else 'Lotes CSV locais, sem consulta ao NetBox'
            nota=(fonte+' — Somente revisão. Não importar estes relatórios. '
                  'Confirme os avisos e a visibilidade da conta. Ausência de LLDP não prova erro. '
                  'Escopo: cabos diretos entre interfaces com ao menos uma ponta na coleta. '
                  'Portas anunciadas sem identificação completa não validam um cabo. '
                  'Dispositivos sem observações locais podem ser membros de uma pilha.')
        else:
            for nome, campos in [('referencia.csv', cabos.INFO), ('cadastrados.csv', cabos.CAB)]:
                local = raiz / nome
                if local.exists():
                    (base / nome).write_bytes(local.read_bytes())
                else:
                    (base / nome).write_text(','.join(campos) + chr(10), encoding='utf-8')
            cabos.BASE=base
            args.saida=base/'resultado'
            cabos.gerar(args)
            nota='Importe somente 01 e 02 OU o arquivo 00 após revisão. Ocupação baseada nos CSVs locais.'
        with ZipFile(destino,'x',ZIP_DEFLATED) as z:
            for f in ['01-reciprocos.csv','02-observacoes.csv','03-sem-par-reciproco.csv']:
                z.write(args.pasta/f,'coleta/'+f)
            for f in sorted(args.saida.glob('*.csv')):
                z.write(f,args.saida.name+'/'+f.name)
            z.writestr('LEIA-ME.txt',nota)
    print('ZIP final:',destino)

if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError) as e:
        raise SystemExit(str(e))
