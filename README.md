# LibreNMS + NetBox | Auditoria de rede

**O cabeamento e o inventário do NetBox correspondem ao que o LibreNMS observa na rede?** Este projeto compara as duas fontes, mostra as pontas de cada ligação e gera uma lista de pendências para a equipe de redes.

**Somente leitura nas APIs** · Python 3.9 ou superior · Sem dependências externas · Relatórios CSV em um ZIP local

[Como executar](#como-executar) · [Como ler o resultado](#como-ler-o-resultado) · [Guia de operação](GUIA.md) · [Testes](#testes)

## Exemplo de uma auditoria

Um switch de acesso anuncia a porta do core pelo LLDP, o protocolo de descoberta de vizinhos. O core também anuncia a porta do switch de acesso. Os dois anúncios representam **um enlace**. O programa procura esse par no NetBox, mesmo se as pontas A e B estiverem invertidas.

| O LibreNMS observou | O NetBox registra | Resultado |
|---|---|---|
| `acesso-01 1/48` ↔ `core 1/1` | Mesmo par, conectado | `CONFERE` |
| `acesso-02 1/48` ↔ `core 1/2` | Duas interfaces livres | `FALTA_CABO` |
| `acesso-03 1/48` ↔ `core 1/3` | A porta do core está em outro cabo | `PORTA_OCUPADA_B` |
| `acesso-04 1/48` → `core 1/4` | Mesmo par cadastrado | `UNILATERAL` |

Exemplo fictício. Um alerta indica o que investigar. Confira a data da coleta, a visibilidade das contas e o caminho físico antes de alterar o cadastro.

```mermaid
flowchart LR
    L["LibreNMS<br/>Vizinhos, portas e inventário"] -->|GET| A["Comparação em Python"]
    N["NetBox<br/>Cabos, interfaces e IPAM"] -->|GET| A
    A --> Z["ZIP local"]
    Z --> E["Enlaces e conflitos"]
    Z --> I["Inventário e divergências"]
    E --> R["Revisão humana"]
    I --> R
```

## Como executar

### 1. Preparar o programa

Baixe e extraia o repositório em **Code → Download ZIP** ou clone-o. No terminal, entre na pasta que contém `empacotar.py` e rode os comandos abaixo.

```bash
python3 empacotar.py
python3 lldp_netbox.pyz --help
```

O arquivo `lldp_netbox.pyz` contém os cinco módulos Python. Você pode copiar apenas esse arquivo para a VM do LibreNMS. Para experimentar o fluxo de aprovação de cabos com dados fictícios, rode `python3 exemplo.py` na pasta do código. O exemplo dispensa rede e tokens.

### 2. Preparar os acessos

- **LibreNMS** — a coleta ao vivo usa `http://127.0.0.1:8000/api/v0/`. Execute na máquina em que esse endereço local atende à API. Use um token de uma conta com acesso de leitura ao escopo desejado.
- **NetBox** — use a URL HTTPS da instalação e um token com escrita desabilitada. A conta precisa visualizar dispositivos, interfaces e cabos. O inventário e o diagnóstico também consultam módulos, VLANs e endereços IP.
- **Token v2** — cole o valor completo `nbt_CHAVE.SEGREDO` quando solicitado. A chave exibida na listagem, sozinha, é insuficiente. O programa acrescenta `Bearer` ou `Token` automaticamente. Tokens v1 também são aceitos.

### 3. Testar o NetBox

Substitua a URL de exemplo pela sua. O teste pede apenas o token do NetBox e informa quantos registros estão visíveis em cada um dos seis recursos. Ele termina no primeiro erro.

```bash
python3 lldp_netbox.pyz --netbox https://netbox.example.org --testar-netbox
```

Se o ambiente exigir uma autoridade certificadora adicional, acrescente `--ca /caminho/ca.pem` a qualquer comando com `--netbox`. Veja [TLS, token e HTTP 403](GUIA.md#diagnostico).

### 4. Executar a auditoria

```bash
python3 lldp_netbox.pyz --netbox https://netbox.example.org --inventario
```

Digite primeiro o token do LibreNMS e depois o do NetBox. Os prompts ocultam a digitação. Para conferir apenas os cabos, remova `--inventario`.

## Como ler o resultado

Abra o `auditoria-lldp-*.zip` na pasta de execução. Em `auditoria/`, comece pelos seguintes arquivos.

| Pergunta | Arquivo |
|---|---|
| Quantos enlaces conferem e quantos exigem revisão? | `00-resumo.csv` |
| Quais portas e cabos preciso investigar? | `02-revisar.csv` |
| Quais anúncios ficaram sem identificação completa? | `03-incompletos.csv` |
| Quais campos de inventário merecem revisão? | `06-revisar-inventario.csv` |
| Qual é o total de verificações por resultado? | `09-resumo-inventario.csv` |

Os arquivos 05 a 09 aparecem com `--inventario`. Um `CONFERE` vale para a linha avaliada. Um cabo pode estar correto e o serial do equipamento, divergente.

**Não importe os relatórios de auditoria.** O projeto também possui um [fluxo separado de geração de CSVs para importação manual](GUIA.md#importacao). Nenhum modo cria ou altera objetos via API.

## O que é possível confirmar

- **Cabos** — pares de interfaces, reciprocidade LLDP, portas ocupadas, conflitos e cabos sem confirmação.
- **Inventário** — nomes, seriais, modelos, plataformas, localização, membros de pilhas e módulos, conforme os dados disponíveis.
- **Portas e IPAM** — estado administrativo, MAC, MTU, velocidade, IP primário, atribuição de endereços, prefixos e catálogo de VLANs.
- **Limites** — LLDP não revela o trajeto por DIOs e patch panels. A presença de um serial na pilha não confirma seu slot. As associações de VLANs e agregações por porta são exibidas conforme o NetBox. A configuração efetiva requer outra fonte.

Consulte o [guia de operação](GUIA.md) para ver as opções offline, os dez relatórios, as regras de comparação, a importação manual e o diagnóstico de falhas.

## Testes

Na pasta do código, execute os testes locais sem credenciais.

```bash
python3 -m unittest -v
```

## Proteção dos dados

Guarde coletas, relatórios, tokens e certificados fora do repositório. Os ZIPs contêm informações de infraestrutura. Para relatar um problema, use exemplos fictícios e remova nomes, endereços e credenciais reais.

## Licença

Distribuído sob a [licença MIT](LICENSE). Ao redistribuir o software, mantenha o aviso de direitos autorais e a licença.
