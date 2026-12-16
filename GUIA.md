# Guia de operação

[Voltar ao README](README.md) · [Relatórios](#relatorios) · [Diagnóstico](#diagnostico) · [Importação manual](#importacao)

## Escolher o modo

Execute em um terminal interativo. Os exemplos usam o pacote gerado por `python3 empacotar.py`. Com o código na máquina, também é possível substituir `python3 lldp_netbox.pyz` por `python3 __main__.py`.

| Objetivo | Opções | Fontes |
|---|---|---|
| Testar credencial e visibilidade | `--netbox URL --testar-netbox` | NetBox |
| Conferir cabos | `--netbox URL` | LibreNMS e NetBox |
| Conferir cabos e inventário | `--netbox URL --inventario` | LibreNMS e NetBox |
| Comparar LLDP anterior com o cadastro atual | `--coleta PASTA --netbox URL` | CSVs e NetBox |
| Comparar LLDP com lotes importados | `--coleta PASTA --comparar-csv lote.csv` | Arquivos locais |
| Preparar candidatos a cabos | Sem opções ou `--coleta PASTA` | LibreNMS ou coleta anterior, mais referências locais |

### Reaproveitar uma coleta

Extraia o ZIP anterior e aponte `--coleta` para a pasta com os três CSVs originais. O horário da observação continua sendo o da coleta original. O modo de inventário exige dados novos das duas APIs.

```bash
python3 lldp_netbox.pyz --coleta ./coleta --netbox https://netbox.example.org
python3 lldp_netbox.pyz --coleta ./coleta --comparar-csv internos.csv externos.csv
```

No segundo comando, forneça lotes sem sobreposição e no formato de cabos do NetBox. Um par ausente nos lotes pode já estar cadastrado no sistema. A auditoria ignora `referencia.csv` e `cadastrados.csv`, exceto quando você fornece um lote explicitamente a `--comparar-csv`.

<a id="relatorios"></a>
## Relatórios de auditoria

A pasta `coleta/` contém `01-reciprocos.csv`, `02-observacoes.csv` e `03-sem-par-reciproco.csv`. O primeiro reúne pares externos. O segundo preserva anúncios individuais, inclusive os internos à pilha. O terceiro lista dispositivos sem par externo recíproco identificado.

Em `auditoria/`, os arquivos 00 a 04 cobrem o LLDP. Com `--inventario`, o programa acrescenta os arquivos 05 a 09.

| Arquivo | Conteúdo |
|---|---|
| `00-resumo.csv` | Total de enlaces por combinação de resultados |
| `01-enlaces.csv` | Portas A e B, evidência LLDP, ID ou lote do cabo, status e ocupação |
| `02-revisar.csv` | Enlaces que exigem análise |
| `03-incompletos.csv` | Nome e porta anunciados, incluindo possíveis correspondências |
| `04-dispositivos.csv` | Nomes ambíguos ou ausentes e dispositivos sem anúncios locais |
| `05-inventario.csv` | Objeto, campo, valores das duas fontes, resultado e observação |
| `06-revisar-inventario.csv` | Divergências e lacunas de informação |
| `07-portas.csv` | Estado, velocidade, duplex, tipo, agregação e associação a VLANs |
| `08-equipamentos.csv` | Host, SO, versão, disponibilidade, horários de coleta, função, inquilino e rack |
| `09-resumo-inventario.csv` | Contagem de verificações por resultado. Um equipamento pode gerar várias linhas |

### Decidir o que fazer com cada alerta

| Resultado | Próxima verificação |
|---|---|
| `CONFERE` | A linha tem evidência consistente nas fontes comparadas |
| `FALTA_CABO` | Confira o trajeto físico. As portas aparecem livres e há LLDP recíproco |
| `PORTA_OCUPADA_A` ou `PORTA_OCUPADA_B` | Consulte a coluna de ocupação. Ela contém o ID do cabo, a referência do lote ou uma reserva |
| `SEM_CONFIRMACAO_LLDP` | Confira a última descoberta e o monitoramento da outra ponta antes de revisar o cadastro |
| `UNILATERAL` | Compare os vizinhos de ambos os dispositivos e a data da coleta |
| `ANUNCIO_CONCORRENTE` ou `OUTRO_ANUNCIO_NA_PORTA` | Consulte também os anúncios incompletos da mesma interface |
| `REVISAR_STATUS` | O cabo tem status diferente de `connected` |
| `AUSENTE_NO_LOTE` | Verifique o cadastro ao vivo antes de concluir que falta um cabo |
| `DIVERGE` ou `REVISAR` | Compare os valores lado a lado. Uma descrição ou sigla diferente pode ser válida |
| `NAO_LOCALIZADO` ou `AUSENTE_NETBOX` | Verifique permissões, nome, interface, escopo e cadastro |
| `AMBIGUO` ou `IDENTIDADE_AMBIGUA` | Confira nomes repetidos, VRFs, grupos de VLAN e numeração dos membros |
| `SEM_EVIDENCIA` ou `FORA_DA_COLETA` | Investigue a cobertura da coleta antes de propor correção |
| `PRESENTE_NA_PILHA` ou `PRESENTE_NO_INVENTARIO` | Serial encontrado no conjunto. Confira a posição por outra fonte |

As colunas A e B são ordenadas para comparar cabos nos dois sentidos. O sufixo de um alerta aponta para a coluna do relatório. Uma linha pode reunir vários motivos. Os anúncios incompletos podem pertencer a portas que já aparecem em `02-revisar.csv`. Somar os dois arquivos superestima a quantidade de cabos.

### Regras e limites

- A comparação usa o nome curto em minúsculas. `acesso.exemplo.org` vira `acesso`. Nomes iguais em domínios diferentes exigem revisão.
- A função `fisica()` em [gerar_cabos.py](gerar_cabos.py) infere membros pelo nome da porta. Por exemplo, `GigabitEthernet2/0/52` do equipamento lógico `acesso` é atribuída a `acesso-2`. Confira a convenção da sua rede.
- A comparação inclui cabos diretos entre duas interfaces quando pelo menos uma ponta pertence à coleta. Outras terminações podem ocupar portas. O programa não percorre painéis passivos.
- Velocidade operacional e capacidade de catálogo podem diferir. Em `07-portas.csv`, o LibreNMS usa bit/s e o NetBox usa kbit/s. A comparação numérica converte as unidades.
- IP de monitoramento e IP primário podem ter funções diferentes. O relatório sinaliza Anycast na gerência para revisão. Endereços repetidos em VRFs e VIDs repetidos em grupos podem ser legítimos. IPv6 link-local fica fora da comparação de endereços.
- Uma falha parcial nas consultas opcionais do LibreNMS aparece como aviso de coleta. Confira essas linhas antes de interpretar ausências como erro.

<a id="diagnostico"></a>
## Diagnóstico

### Token do NetBox e HTTP 403

No perfil do usuário, crie um token com escrita desabilitada. Guarde em local seguro o token completo exibido na criação. A versão v2 tem o formato `nbt_CHAVE.SEGREDO`. A lista do NetBox pode exibir apenas o identificador. Cole o valor completo no prompt oculto, sem aspas ou prefixos. Se perdeu o segredo, gere outro token de leitura.

```bash
python3 lldp_netbox.pyz --netbox https://netbox.example.org --testar-netbox
```

O teste solicita um registro de cada recurso e mostra a contagem visível. Um retorno bem-sucedido com zero registros também pode indicar visibilidade limitada. O diagnóstico para no primeiro erro. Corrija a causa indicada e repita.

| Sintoma | Como investigar |
|---|---|
| Token inválido ou incompleto | Confira se copiou o valor completo, incluindo a parte depois do ponto |
| Token desativado ou expirado | Confira a validade no perfil do NetBox |
| Origem não permitida | Compare a restrição do token com o IP de saída reconhecido pelo NetBox |
| Acesso negado a um recurso | Confira as permissões de visualização e os filtros de objetos da conta |
| Credencial ausente ou resposta HTML | Verifique a URL base, o proxy reverso e o encaminhamento de Authorization |
| Erro ao consultar o LibreNMS | Confira se a API local responde na porta 8000 da máquina que executa o programa |

### Cadeia TLS

Mantenha a validação HTTPS ativa. Se o servidor omitir um intermediário, peça à equipe responsável para corrigir a cadeia entregue pelo servidor. Para usar um certificado público de CA confiável em formato PEM, acrescente `--ca` ao comando.

```bash
python3 lldp_netbox.pyz --netbox https://netbox.example.org --testar-netbox --ca /caminho/ca.pem
python3 lldp_netbox.pyz --netbox https://netbox.example.org --inventario --ca /caminho/ca.pem
```

O programa rejeita redirecionamentos e usa conexão direta. Use o endereço HTTPS final da instalação. Guarde o PEM fora do repositório. O programa nunca precisa da chave privada do servidor.

<a id="importacao"></a>
## Importação manual de cabos

Somente o modo de preparação gera candidatos. Ele usa listas locais de aprovação e ocupação, separadas da auditoria via API.

1. Execute `python3 lldp_netbox.pyz` na VM. Extraia `resultado-lldp-*.zip` em uma pasta separada e revise `resultado/03-pendencias.csv`. Sem pares aprovados, é normal que os lotes estejam vazios.
2. Na pasta de execução, copie [referencia.csv.example](referencia.csv.example) para `referencia.csv` e [cadastrados.csv.example](cadastrados.csv.example) para `cadastrados.csv`. Mantenha os cabeçalhos.
3. Em `referencia.csv`, registre os pares revisados. Use `externo` entre equipamentos lógicos e `interno` entre membros da mesma pilha. Em `cadastrados.csv`, informe os cabos já existentes. A opção `--existentes arquivo.csv` aceita lotes adicionais e pode ser repetida.
4. Rode `python3 lldp_netbox.pyz --coleta ./coleta` a partir da pasta com as referências. Aponte para os três CSVs extraídos no primeiro passo.

Exemplo fictício de `referencia.csv`

```csv
dispositivo_A,porta_A,dispositivo_B,porta_B,motivo
acesso,GigabitEthernet1/0/48,core,Ten-GigabitEthernet1/0/2,externo
```

Na pasta `resultado/`, confira as pendências, os cabos já cadastrados (`04`) e os anúncios incompletos (`05`). Verifique se as duas portas continuam livres no NetBox e confirme o trajeto físico. Os candidatos usam status `connected`.

Em **Conexões → Cabos → Importar**, use CSV com vírgula. Escolha **uma** das alternativas para evitar duplicidade.

- `00-todos-candidatos.csv` para o lote completo.
- `01-cabos-externos.csv` e/ou `02-cabos-internos.csv` para importar por grupo.

Após a importação, atualize o controle local e repita a auditoria online.

## Referência do código

| Arquivo | Responsabilidade |
|---|---|
| [__main__.py](__main__.py) | Opções de execução, pastas e ZIP |
| [lldp_leitura.py](lldp_leitura.py) | Leitura da API do LibreNMS e observações LLDP |
| [auditoria.py](auditoria.py) | Consulta paginada ao NetBox, diagnóstico e comparação de enlaces |
| [inventario.py](inventario.py) | Verificações do inventário e IPAM |
| [gerar_cabos.py](gerar_cabos.py) | Normalização de portas e candidatos para importação |
| [empacotar.py](empacotar.py) | Montagem do pacote sem dados de inventário |

Documentação das APIs — [LibreNMS](https://docs.librenms.org/API/) e [NetBox](https://netboxlabs.com/docs/netbox/integrations/rest-api/).
