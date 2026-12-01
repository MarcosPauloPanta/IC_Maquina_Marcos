# Protocolo serial e firmware — v0.1.0

## 1. Escopo

Este documento descreve `firmware/controller.ino`, firmware de teste incluído no repositório para Arduino Uno, CNC Shield V3 e drivers A4988. Ele não é o firmware original da máquina e não deve ser gravado na placa original sem autorização e procedimento específico.

Comunicação serial: 115200 baud, texto ASCII, um comando por linha terminada em newline.

## 2. Pinagem declarada no sketch

| Função | Pino Arduino |
|---|---:|
| X STEP | D2 |
| X DIR | D5 |
| Y STEP | D3 |
| Y DIR | D6 |
| Z STEP | D4 |
| Z DIR | D7 |
| ENABLE compartilhado | D8 |
| X+ / X− | D9 / A0 |
| Y+ / Y− | D10 / A1 |
| Z+ / Z− | D11 / A2 |

As seis entradas usam `INPUT` e pressionado = HIGH. O circuito externo deve fornecer níveis definidos (sem entradas flutuantes); confirme polaridade e condicionamento elétrico antes de energizar os motores.

Convenção lógica do sketch: Z+ = descida; Z− = subida. A convenção lógica precisa ser comparada com o sentido mecânico real.

## 3. Comandos aceitos

| Comando | Parâmetros | Resposta/efeito esperado |
|---|---|---|
| `PING` | nenhum | `PONG` |
| `STATUS` | nenhum | `STATUS MODE=n` |
| `LIMITS` | nenhum | Estado dos fins de curso Z (compatibilidade). |
| `BUTTONS` | nenhum | Estado dos seis fins de curso (LIVRE/PRESSED). |
| `POS` | nenhum | `POS X=n Y=n Z=n` (contadores em passos) |
| `ZERO` | opcional: X/Y/Z | Zera todos os contadores ou somente o eixo indicado; responde `OK ZERO`. |
| `MOVE X` | passos com sinal, passos/s | Movimento finito no eixo; responde `ACK MOVE`, depois `DONE` ou status de limite. |
| `JOG_START X` | direção +1/−1, passos/s | Inicia ou renova JOG; responde `ACK JOG` ao iniciar. |
| `JOG_STOP` | nenhum | Interrompe JOG; responde `OK JOG_STOP`. |
| `STOP` | nenhum | Interrompe o modo atual; responde `OK STOP`. |
| `Z_APPROACH` | passos de descida, passos/s, passos de recuo | Inicia aproximação Z; termina por botão ou quantidade máxima de passos. |
| `Z_RETRACT` | passos, passos/s | Comanda subida Z; responde `ACK Z_RETRACT`, depois `DONE Z_RETRACT`. |

Os nomes X/Y/Z são intercambiáveis nos comandos `MOVE` e `JOG_START`, desde que o eixo esteja válido. O firmware rejeita comandos inválidos ou movimentos incompatíveis enquanto outro modo está ativo, com respostas `ERR ...` ou `ERR BUSY`.

## 4. Lógica de movimento

O firmware mantém um estado de movimento (ocioso, movimento finito, JOG, aproximação Z ou retração Z). O loop principal lê comandos e executa pulsos de passo para o eixo ativo. Há somente um eixo em movimento por vez.

- Velocidade aceita pelo firmware: 1 a 10000 passos/s.
- Pulso STEP declarado: 5 microssegundos.
- JOG tem timeout de 300 ms sem renovação.
- Drivers são desligados após 2000 ms ociosos.
- X e Y têm limites de software de ±10000 passos no contador do firmware.
- Os seis fins de curso direcionais (X+/X−, Y+/Y−, Z+/Z−) são verificados durante os movimentos. Ao atingir o fim no sentido do movimento, o firmware executa recuo automático a 500 passos/s até o interruptor liberar, limitado a 200 passos.
- ENABLE é ativo em LOW para os drivers A4988 no sketch.

Esses valores são parâmetros de software do sketch; não representam limites mecânicos certificados.

## 5. Aproximação e retração Z

### `Z_APPROACH down_steps speed retract_steps`

1. Valida quantidade de passos, recuo e velocidade.
2. Exige firmware ocioso.
3. Se o fim Z+ já estiver pressionado, rejeita a descida com `LIMIT Z+`.
4. Caso contrário inicia descida lógica Z+.
5. Durante a aproximação, se o fim Z+ for detectado, interrompe a descida, recua até o interruptor liberar (máximo de 200 passos) e responde `Z_APPROACH_READY LIMIT_Z+ BACKOFF_DONE`.
6. Se a quantidade máxima de passos terminar primeiro, responde `Z_APPROACH_READY MAX_STEPS`.

O parâmetro `retract_steps` é validado/recebido, mas a retração é comandada separadamente pela GUI com `Z_RETRACT`; não ocorre automaticamente dentro de `Z_APPROACH`.

### `Z_RETRACT steps speed`

Comanda subida lógica Z−. O firmware bloqueia a retração se o fim de curso Z− estiver pressionado. O fim Z+ não bloqueia a subida, pois o movimento se afasta dele.

## 6. Relação com a GUI

A GUI espera respostas do firmware pelo controlador serial. Na análise, X e Z usam velocidade fixa de 500 passos/s. Para cada ponto, a GUI envia movimento X (se necessário), aproximação Z, aguarda a permanência individual e então envia retração Z.

A GUI trata `Z_APPROACH_READY MAX_STEPS` e `Z_APPROACH_READY LIMIT_Z+ BACKOFF_DONE` como chegadas válidas para iniciar a permanência. Assim, o tempo de permanência começa após o fim da aproximação, mas esse fim pode ter ocorrido por limite de passos sem contato físico.

## 7. Limitações técnicas

- Os contadores de posição são contadores de pulsos, não encoders.
- Não há homing físico implementado/validado neste firmware.
- Os limites X/Y são limites de software baseados nos contadores; perdem referência após perda de passos ou ZERO em local desconhecido.
- As entradas dos botões dependem da ligação elétrica e do nível lógico real.
- O timeout JOG não é um circuito de emergência independente.
- STOP é um comando serial e depende de comunicação/firmware funcionais.
- O firmware usa `String` para acumular comandos seriais; não foi documentado teste de robustez prolongado.
- Nenhum teste físico integral é declarado por esta documentação.

## 8. Segurança

Antes de ligar motores:
1. conferir a placa correta e a pinagem;
2. conferir o circuito dos seis fins de curso e seu nível elétrico;
3. testar PING/BUTTONS/LIMITS sem motores;
4. testar um eixo por vez com deslocamento curto;
5. confirmar que os sentidos +/− e os limites correspondem à mecânica;
6. manter STOP e corte de energia acessíveis.

**Não sobrescreva o firmware original da máquina.** Use o sketch somente na placa de teste/controlador pretendida, depois de confirmar a identificação da placa e a fiação.


## 9. Fins de curso dos três eixos

| Sentido | Pino Arduino |
|---|---|
| X+ | D9 |
| X− | A0 |
| Y+ | D10 |
| Y− | A1 |
| Z+ | D11 |
| Z− | A2 |

Os seis interruptores são fins de curso, não comandos de movimento. O firmware consulta o fim correspondente ao sentido antes de iniciar e durante cada movimento. Ao detectar o fim de curso do sentido em que o eixo está andando, interrompe o avanço e executa um recuo automático no sentido contrário para liberar o interruptor. O recuo ocorre a 500 passos/s até o interruptor que disparou liberar, com limite máximo de 200 passos (aproximadamente 1 mm a 200 passos/mm). Os parâmetros são `LIMIT_BACKOFF_STEPS` e `LIMIT_BACKOFF_SPEED_SPS`. Se o interruptor não liberar dentro desse limite, o firmware retorna erro e não continua o movimento. Se o fim oposto estiver acionado, o recuo é bloqueado por segurança.

O painel **Testar 6 botões** na GUI mostra LIVRE/PRESSIONADO para cada fim de curso; não aciona motores. A lógica de movimento continua permitindo apenas um eixo por vez. As entradas estão como `INPUT`, pressionado = HIGH: o circuito deve garantir níveis lógicos definidos e compatíveis com 5 V, sem entradas flutuantes.
