// ============================================================
// CONTROLADOR DE MOTORES — SEIS FINS DE CURSO
// CNC Shield V3 + A4988 + Arduino Uno
// ============================================================
//
// FUNCAO DOS SEIS BOTOES
// ----------------------
// Estes botoes NAO comandam JOG. Sao fins de curso:
//   X+ = A0, X- = A2
//   Y+ = A3, Y- = A4
//   Z+ = D12, Z- = D13
//
// Com a fiacao documentada neste firmware (contato NO entre pino
// e GND + INPUT_PULLUP):
//   SOLTO      = HIGH = movimento permitido naquela direcao
//   PRESSIONADO= LOW  = movimento bloqueado naquela direcao
//
// Ao atingir um fim de curso, o movimento naquela direcao para.
// O movimento no sentido contrario continua permitido para afastar
// o eixo do interruptor.
//
// IMPORTANTE SOBRE SEGURANCA:
// Para uma instalacao mais segura contra fio rompido, prefira usar
// o contato NC de cada microswitch entre o pino e GND. Nesse caso,
// a logica eletrica deve ser invertida (ver LIMIT_ACTIVE_STATE abaixo).
// Antes de mudar a constante, confirme a fiacao com multimetro.
//
// LIMITES ANTIGOS DO Z MANTIDOS COMO PROTECAO ADICIONAL:
//   superior = A1; inferior = D11
//
// REGRA: somente UM eixo pode se mover por vez.
//
// PINAGEM DOS MOTORES — CNC SHIELD V3
//   X STEP D2 DIR D5
//   Y STEP D3 DIR D6
//   Z STEP D4 DIR D7
//   ENABLE D8 (ativo em LOW)
//
// COMANDOS SERIAIS:
//   PING
//   STATUS
//   MOVE X 1 1000
//   MOVE X -1 1000
//   JOG X 1
//   JOG X -1
//   STOP
//   SEEK_Z_DOWN
//
// ============================================================

const long BAUD_RATE = 115200;

// LOW: botoes NO ligados entre entrada e GND (configuracao
// documentada no firmware anterior).
// HIGH: usar contato NC entre entrada e GND; pressionar abre o
// contato e a entrada sobe para HIGH com INPUT_PULLUP.
const uint8_t LIMIT_ACTIVE_STATE = LOW;

const uint8_t X_STEP = 2;
const uint8_t X_DIR  = 5;
const uint8_t Y_STEP = 3;
const uint8_t Y_DIR  = 6;
const uint8_t Z_STEP = 4;
const uint8_t Z_DIR  = 7;
const uint8_t ENABLE_PIN = 8;

const uint8_t TOP_BUTTON    = A1;
const uint8_t BOTTOM_BUTTON = 11;

struct LimitSwitch {
  uint8_t pin;
  char axis;
  int8_t direction;
};

const LimitSwitch LIMIT_SWITCHES[] = {
  {A0, 'X',  1},  // X+
  {A2, 'X', -1},  // X-
  {A3, 'Y',  1},  // Y+
  {A4, 'Y', -1},  // Y-
  {12, 'Z',  1},  // Z+
  {13, 'Z', -1}   // Z-
};

const uint8_t LIMIT_SWITCH_COUNT =
  sizeof(LIMIT_SWITCHES) / sizeof(LIMIT_SWITCHES[0]);

const unsigned int STEP_INTERVAL_US = 1500;
const unsigned int STEP_PULSE_US = 5;

bool moving = false;
char moving_axis = 'X';
int moving_direction = 1;
long remaining_steps = 0;

uint8_t stepPin(char axis) {
  if (axis == 'X') return X_STEP;
  if (axis == 'Y') return Y_STEP;
  return Z_STEP;
}

uint8_t dirPin(char axis) {
  if (axis == 'X') return X_DIR;
  if (axis == 'Y') return Y_DIR;
  return Z_DIR;
}

bool validAxis(char axis) {
  return axis == 'X' || axis == 'Y' || axis == 'Z';
}

// Bloqueia somente o sentido protegido pelo fim de curso acionado.
// O sentido contrario permanece livre para permitir afastamento.
bool limitPressed(char axis, int direction) {
  for (uint8_t i = 0; i < LIMIT_SWITCH_COUNT; i++) {
    if (LIMIT_SWITCHES[i].axis == axis &&
        LIMIT_SWITCHES[i].direction == direction &&
        digitalRead(LIMIT_SWITCHES[i].pin) == LIMIT_ACTIVE_STATE) {
      return true;
    }
  }

  // Mantem os dois limites anteriores do Z como protecao adicional.
  if (axis == 'Z' && direction < 0 &&
      digitalRead(BOTTOM_BUTTON) == LOW) return true;

  if (axis == 'Z' && direction > 0 &&
      digitalRead(TOP_BUTTON) == LOW) return true;

  return false;
}

void pulseStep(char axis) {
  digitalWrite(stepPin(axis), HIGH);
  delayMicroseconds(STEP_PULSE_US);
  digitalWrite(stepPin(axis), LOW);
  delayMicroseconds(STEP_INTERVAL_US);
}

void stopMotion() {
  moving = false;
  remaining_steps = 0;
}

void startMove(char axis, int direction, long steps) {
  if (!validAxis(axis) || steps <= 0 ||
      (direction != 1 && direction != -1)) {
    Serial.println("ERR BAD_MOVE");
    return;
  }

  // Intertravamento: somente um eixo pode estar em movimento.
  if (moving) {
    Serial.println("ERR BUSY");
    return;
  }

  if (limitPressed(axis, direction)) {
    Serial.println("LIMIT");
    return;
  }

  digitalWrite(dirPin(axis), direction > 0 ? HIGH : LOW);
  moving_axis = axis;
  moving_direction = direction;
  remaining_steps = steps;
  moving = true;
  Serial.println("ACK MOVE");
}

void startJog(char axis, int direction) {
  if (!validAxis(axis) || (direction != 1 && direction != -1)) {
    Serial.println("ERR BAD_JOG");
    return;
  }

  if (moving) {
    Serial.println("ERR BUSY");
    return;
  }

  if (limitPressed(axis, direction)) {
    Serial.println("LIMIT");
    return;
  }

  digitalWrite(dirPin(axis), direction > 0 ? HIGH : LOW);
  moving_axis = axis;
  moving_direction = direction;
  remaining_steps = 2147483647L;
  moving = true;
}

void executeMotion() {
  if (!moving) return;

  // Reavalia o fim de curso antes de cada pulso STEP.
  if (limitPressed(moving_axis, moving_direction)) {
    stopMotion();
    Serial.println("LIMIT");
    return;
  }

  pulseStep(moving_axis);
  remaining_steps--;

  if (remaining_steps <= 0) {
    stopMotion();
    Serial.println("DONE");
  }
}

// Leitura serial incremental: evita readStringUntil() bloquear o loop
// enquanto uma linha serial incompleta aguarda o timeout.
bool readSerialLine(String &line) {
  static char buffer[64];
  static uint8_t length = 0;

  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;

    if (c == '\n') {
      buffer[length] = '\0';
      line = String(buffer);
      length = 0;
      return true;
    }

    if (length < sizeof(buffer) - 1) {
      buffer[length++] = c;
    } else {
      length = 0; // descarta linha excessiva
    }
  }

  return false;
}

void seekZDown() {
  if (moving) {
    Serial.println("ERR BUSY");
    return;
  }

  if (limitPressed('Z', -1)) {
    Serial.println("LIMIT Z_BOTTOM_ALREADY");
    return;
  }

  digitalWrite(Z_DIR, LOW);
  moving_axis = 'Z';
  moving_direction = -1;
  moving = true;
  Serial.println("ACK SEEK_Z_DOWN");

  while (moving) {
    if (limitPressed('Z', -1)) {
      stopMotion();
      Serial.println("LIMIT Z_BOTTOM");
      return;
    }

    String command;
    if (readSerialLine(command)) {
      command.trim();
      command.toUpperCase();

      if (command == "STOP") {
        stopMotion();
        Serial.println("ACK STOP");
        return;
      }

      Serial.println("ERR BUSY");
    }

    pulseStep('Z');
  }
}

void handleCommand(String command) {
  command.trim();
  command.toUpperCase();
  if (command.length() == 0) return;

  if (command == "PING") {
    Serial.println("PONG");
    return;
  }

  if (command == "STATUS") {
    if (moving) {
      Serial.print("BUSY ");
      Serial.println(moving_axis);
    } else {
      Serial.println("IDLE");
    }
    return;
  }

  if (command == "STOP") {
    stopMotion();
    Serial.println("ACK STOP");
    return;
  }

  if (command == "SEEK_Z_DOWN") {
    seekZDown();
    return;
  }

  char axis;
  int direction;
  long steps;

  if (sscanf(command.c_str(), "MOVE %c %d %ld",
             &axis, &direction, &steps) == 3) {
    startMove(axis, direction, steps);
    return;
  }

  if (sscanf(command.c_str(), "JOG %c %d",
             &axis, &direction) == 2) {
    startJog(axis, direction);
    return;
  }

  Serial.println("ERR UNKNOWN_COMMAND");
}

void setup() {
  pinMode(X_STEP, OUTPUT);
  pinMode(X_DIR, OUTPUT);
  pinMode(Y_STEP, OUTPUT);
  pinMode(Y_DIR, OUTPUT);
  pinMode(Z_STEP, OUTPUT);
  pinMode(Z_DIR, OUTPUT);

  pinMode(ENABLE_PIN, OUTPUT);
  digitalWrite(ENABLE_PIN, LOW); // A4988 habilitados

  pinMode(TOP_BUTTON, INPUT_PULLUP);
  pinMode(BOTTOM_BUTTON, INPUT_PULLUP);

  for (uint8_t i = 0; i < LIMIT_SWITCH_COUNT; i++) {
    pinMode(LIMIT_SWITCHES[i].pin, INPUT_PULLUP);
  }

  digitalWrite(X_STEP, LOW);
  digitalWrite(Y_STEP, LOW);
  digitalWrite(Z_STEP, LOW);

  Serial.begin(BAUD_RATE);
  Serial.println("READY LIMIT_CONTROLLER");
}

void loop() {
  String command;
  if (readSerialLine(command)) {
    handleCommand(command);
  }

  executeMotion();
}
