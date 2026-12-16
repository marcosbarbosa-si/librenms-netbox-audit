"""Testes locais com inventário sintético. Não precisam de tokens."""
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import auditoria as a


def ponta(i):
    return {'object_type':'dcim.interface', 'object_id':i}


def exemplo():
    return {
        'devices':[dict(id=1,name='A'), dict(id=2,name='B.dominio')],
        'interfaces':[dict(id=i, device={'id':d}, name=p, cable={'id':8} if i<3 else None,
                           mark_connected=False)
                      for i,d,p in [(1,1,'1/1'),(2,2,'1/2'),(3,2,'1/3')]],
        'cables':[dict(id=8, a_terminations=[ponta(2)], b_terminations=[ponta(1)],
                       status={'value':'connected'})]
    }


class Teste(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.db=exemplo()
        self.obs=['1;1;a.local;1/1;2;2;b;1/2;Recíproco;1;b;1/2',
                  '2;2;b;1/2;1;1;a.local;1/1;Recíproco;1;a;1/1']

    def executar(self):
        hdr='device_id_A;port_id_A;dispositivo_A;porta_A;device_id_B;port_id_B;dispositivo_B;porta_B;situacao;ativo;nome_anunciado;porta_anunciada'
        (self.base/'02-observacoes.csv').write_text('\n'.join([hdr]+self.obs), encoding='utf8')
        (self.base/'03-sem-par-reciproco.csv').write_text('device_id;dispositivo\n', encoding='utf8')
        return [r[-1] for r in a.auditar(self.base,self.base/'out',self.db)]

    def test_inverso_e_inativo(self):
        self.obs.append('1;1;a;1/1;2;3;b;1/3;Inativo;0;b;1/3')
        self.assertEqual(self.executar(),['CONFERE'])

    def test_unilateral(self):
        self.obs.pop()
        self.assertEqual(self.executar(),['UNILATERAL'])

    def test_outra_ponta(self):
        self.obs=[r.replace('2;2;b;1/2','2;3;b;1/3') for r in self.obs]
        revisao=self.executar()
        self.assertIn('PORTA_OCUPADA_A',revisao)
        self.assertTrue(any('SEM_CONFIRMACAO_LLDP' in r for r in revisao))

    def test_extra_e_nome_anunciado(self):
        self.obs.append('1;1;a;1/1;1;;a;porta;Ponta sem identificação completa;1;fw;porta')
        self.assertEqual(self.executar(),['ANUNCIO_CONCORRENTE'])
        with (self.base/'out/03-incompletos.csv').open(encoding='utf-8-sig') as f:
            self.assertEqual(next(csv.DictReader(f))['nome_anunciado'],'fw')

    def liberar(self):
        self.db['cables']=[]
        for i in self.db['interfaces']:
            i['cable']=None

    def test_livre(self):
        self.liberar()
        self.assertEqual(self.executar(),['FALTA_CABO'])

    def test_reservada(self):
        self.liberar()
        self.db['interfaces'][0]['mark_connected']=True
        self.assertEqual(self.executar(),['PORTA_OCUPADA_A'])

    def test_ambiguo(self):
        self.db['devices'].append(dict(id=7,name='a.outro'))
        self.assertIn('AMBIGUO_A',self.executar()[0])

    def test_membro(self):
        self.obs=[r.replace('1/1','2/1') for r in self.obs]
        self.db['devices'][0]['name']='a-2'
        self.db['interfaces'][0]['name']='2/1'
        self.assertEqual(self.executar(),['CONFERE'])

    def test_paginacao(self):
        def pag(nome, n):
            return dict(count=2, results=[dict(id=n+1,name='teste')],next=n==0)
        self.assertEqual(len(a.paginar('devices',pag)),2)
        with self.assertRaises(ValueError):
            a.paginar('devices',lambda *args: pag('devices',0))

    def test_apenas_get(self):
        def abrir(req,timeout):
            self.assertEqual(req.get_method(),'GET')
            self.assertTrue(req.full_url.startswith('https://exemplo.test/api/dcim/'))
            self.assertEqual(req.get_header('Authorization'),'Bearer nbt_exemplo.teste')
            dados=self.db[req.full_url.split('/')[-2]]
            return io.BytesIO(json.dumps(dict(count=len(dados),results=dados,next=None)).encode())
        with patch.object(a.sys.stdin,'isatty',return_value=True), \
                patch.object(a,'getpass',return_value='nbt_exemplo.teste'), \
                patch.object(a,'build_opener') as op:
            op.return_value.open.side_effect=abrir
            self.assertEqual(a.consultar('https://exemplo.test'),self.db)
            self.assertEqual(op.return_value.open.call_count,3)
        with self.assertRaises(ValueError):
            a.consultar('http://exemplo.test')

