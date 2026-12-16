"""Testes sem rede para o diagnóstico de acesso ao NetBox."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import auditoria


class Diagnostico(unittest.TestCase):
    def setUp(self):
        patches = [patch.object(auditoria.sys.stdin, 'isatty', return_value=True),
                   patch.object(auditoria, 'getpass', return_value='nbt_chave.exemplo'),
                   patch.object(auditoria, 'build_opener')]
        for item in patches:
            self.addCleanup(item.stop)
        _, self.prompt, opener = [item.start() for item in patches]
        self.abrir = opener.return_value.open

    def executar(self):
        auditoria.consultar('https://netbox.example.org', completo=True, testar=True)

    def test_somente_chave(self):
        self.prompt.return_value = 'nbt_chave'
        with self.assertRaisesRegex(ValueError, 'incompleto'):
            self.executar()
        self.abrir.assert_not_called()

    def test_seis_recursos(self):
        rotas = []

        def resposta(req, timeout):
            self.assertEqual(req.get_method(), 'GET')
            url = urlsplit(req.full_url)
            self.assertEqual(parse_qs(url.query)['limit'], ['1'])
            rotas.append(url.path)
            return io.BytesIO(b'{"count":0,"results":[]}')

        self.abrir.side_effect = resposta
        self.executar()
        self.assertCountEqual(rotas, [
            '/api/dcim/devices/', '/api/dcim/interfaces/', '/api/dcim/cables/',
            '/api/dcim/modules/', '/api/ipam/vlans/', '/api/ipam/ip-addresses/',
        ])

    def test_recusa_sem_expor_dados(self):
        corpo = json.dumps({'detail': 'Source IP 192.0.2.1 is not permitted',
                            'other': 'segredo-ficticio'}).encode()
        self.abrir.side_effect = HTTPError('https://netbox.example.org', 403,
                                          'Forbidden', {}, io.BytesIO(corpo))
        with self.assertRaisesRegex(ValueError, 'HTTP 403.*Origem') as erro:
            self.executar()
        for dado in ('192.0.2.1', 'segredo-ficticio', self.prompt.return_value):
            self.assertNotIn(dado, str(erro.exception))
        self.assertEqual(self.abrir.call_count, 1)

    def test_html_do_proxy(self):
        self.abrir.side_effect = HTTPError('https://netbox.example.org', 403,
                                          'Forbidden', {}, io.BytesIO(b'<html>SSO</html>'))
        with self.assertRaisesRegex(ValueError, 'sem JSON'):
            self.executar()

