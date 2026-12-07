// ============================================================
// CONTROLADOR DE MOTORES - CNC SHIELD V3 + A4988 + Arduino Uno
// CONFIGURACAO ATUAL DO HARDWARE
// ============================================================
// Eixos fisicos:
//   X -> slot X
//   Y -> slot Y
//   Z -> slot Z
//
// PINAGEM CNC SHIELD V3:
//   X STEP = D2 | X DIR = D5
//   Y STEP = D3 | Y DIR = D6
//   Z STEP = D4 | Z DIR = D7
//   ENABLE = D8
//
// FINS DE CURSO (polaridade medida):
//   X+ = D9  | X- = A0 | PRESSIONADO = LOW
//   Y+ = D10 | Y- = A1 | PRESSIONADO = LOW
//   Z+ = D11 | Z- = A2 | PRESSIONADO = HIGH
// Entradas configuradas como INPUT para preservar os niveis medidos.
//
// CONVENCAO LOGICA DO PROJETO:
//   Z+ = DESCIDA
//   Z- = SUBIDA
//
// SEGURANCA:
//   1. Somente UM eixo pode se mover por vez.
//   2. STOP interrompe movimento.
//   3. JOG possui timeout (dead-man).
//   4. Os seis fins de curso sao verificados antes de cada passo.
//   5. Drivers sao desligados apos periodo parado para reduzir aquecimento.
//
// PROTOCOLO:
//   PING
//   STATUS
//   LIMITS
//   POS
//   ZERO [X|Y|Z]
//   MOVE X|Y|Z +/-steps speed
//   JOG_START X|Y|Z +/-1 speed
//   JOG_STOP
//   STOP
//   Z_APPROACH down_steps speed retract_steps
//   Z_RETRACT steps speed
// ============================================================

const unsigned long BAUD_RATE = 115200;

const uint8_t X_STEP = 2;
const uint8_t X_DIR  = 5;
const uint8_t Y_STEP = 3;
const uint8_t Y_DIR  = 6;
const uint8_t Z_STEP = 4;
const uint8_t Z_DIR  = 7;
const uint8_t ENABLE_PIN = 8;

// Fins de curso: os tres pinos digitais sao os limites positivos;
 // os tres pinos analogicos sao os limites negativos.
const uint8_t X_POS_LIMIT = 9;
const uint8_t Y_POS_LIMIT = 10;
const uint8_t Z_POS_LIMIT = 11;
const uint8_t X_NEG_LIMIT = A0;
const uint8_t Y_NEG_LIMIT = A1;
const uint8_t Z_NEG_LIMIT = A2;
const uint8_t X_POS_ACTIVE_LEVEL = LOW;
const uint8_t X_NEG_ACTIVE_LEVEL = LOW;
const uint8_t Y_POS_ACTIVE_LEVEL = LOW;
const uint8_t Y_NEG_ACTIVE_LEVEL = LOW;
const uint8_t Z_POS_ACTIVE_LEVEL = HIGH;
const uint8_t Z_NEG_ACTIVE_LEVEL = HIGH;

// Recuo automatico curto apos acionar um fim de curso.
const long LIMIT_BACKOFF_STEPS = 30;
const unsigned long LIMIT_BACKOFF_SPEED_SPS = 200;

const unsigned int STEP_PULSE_US = 5;
const unsigned long JOG_TIMEOUT_MS = 300;
const unsigned long IDLE_DISABLE_MS = 2000;
const unsigned int ENABLE_SETTLE_MS = 2;

const long X_MIN_STEPS = -10000;
const long X_MAX_STEPS = 10000;
const long Y_MIN_STEPS = -10000;
const long Y_MAX_STEPS = 10000;

enum MotionMode {
  IDLE,
  NORMAL_MOVE,
  CONTINUOUS_JOG,
  Z_APPROACH_DOWN,
  Z_RETRACT,
  LIMIT_BACKOFF
};

MotionMode mode = IDLE;
char moving_axis = 'X';
int moving_direction = 1;
long remaining_steps = 0;
unsigned long moving_speed_sps = 500;
unsigned long last_jog_ms = 0;
unsigned long last_activity_ms = 0;
long position_steps[3] = {0, 0, 0};
bool drivers_enabled = false;
bool backoff_from_z_approach = false;
String input_line;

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

uint8_t axisIndex(char axis) {
  if (axis == 'X') return 0;
  if (axis == 'Y') return 1;
  return 2;
}

bool validAxis(char axis) {
  return axis == 'X' || axis == 'Y' || axis == 'Z';
}

bool limitPressed(uint8_t pin, uint8_t activeLevel) {
  return digitalRead(pin) == activeLevel;
}

bool xPositivePressed() { return limitPressed(X_POS_LIMIT, X_POS_ACTIVE_LEVEL); }
bool xNegativePressed() { return limitPressed(X_NEG_LIMIT, X_NEG_ACTIVE_LEVEL); }
bool yPositivePressed() { return limitPressed(Y_POS_LIMIT, Y_POS_ACTIVE_LEVEL); }
bool yNegativePressed() { return limitPressed(Y_NEG_LIMIT, Y_NEG_ACTIVE_LEVEL); }
bool zPositivePressed() { return limitPressed(Z_POS_LIMIT, Z_POS_ACTIVE_LEVEL); }
bool zNegativePressed() { return limitPressed(Z_NEG_LIMIT, Z_NEG_ACTIVE_LEVEL); }

// Compatibilidade com as mensagens ja utilizadas pela GUI:
// TOP = Z- (A2) e BOTTOM = Z+ (D11).
bool zTopPressed() { return zNegativePressed(); }
bool zBottomPressed() { return zPositivePressed(); }

bool limitBlocks(char axis, int direction) {
  if (axis == 'X') return direction > 0 ? xNegativePressed() : xPositivePressed();
  if (axis == 'Y') return direction > 0 ? yPositivePressed() : yNegativePressed();
  if (axis == 'Z') return direction > 0 ? zPositivePressed() : zNegativePressed();
  return true;
}

bool validSpeed(long speed) {
  return speed >= 1 && speed <= 10000;
}

unsigned long intervalUs(unsigned long speed) {
  unsigned long value = 1000000UL / max(1UL, speed);
  if (value < STEP_PULSE_US + 2) value = STEP_PULSE_US + 2;
  return value;
}

void enableDrivers() {
  last_activity_ms = millis();
  if (drivers_enabled) return;
  digitalWrite(ENABLE_PIN, LOW);
  drivers_enabled = true;
  delay(ENABLE_SETTLE_MS);
}

void disableDrivers() {
  digitalWrite(ENABLE_PIN, HIGH);
  drivers_enabled = false;
}

void pulseStep(char axis, unsigned long speed) {
  unsigned long interval = intervalUs(speed);
  digitalWrite(stepPin(axis), HIGH);
  delayMicroseconds(STEP_PULSE_US);
  digitalWrite(stepPin(axis), LOW);
  unsigned long rest = interval - STEP_PULSE_US;
  if (rest > 0) delayMicroseconds(rest);
}

bool softLimitBlocks(char axis, int direction) {
  if (axis != 'X' && axis != 'Y') return false;
  long pos = position_steps[axisIndex(axis)];
  long minimum = axis == 'X' ? X_MIN_STEPS : Y_MIN_STEPS;
  long maximum = axis == 'X' ? X_MAX_STEPS : Y_MAX_STEPS;
  return (direction < 0 && pos <= minimum) ||
         (direction > 0 && pos >= maximum);
}

// Z+ = DESCIDA / Z- = SUBIDA.
// Se o sentido mecanico do motor estiver invertido, altere SOMENTE
// os dois niveis abaixo. Os botoes nao devem ser trocados por isso.
void setDirection(char axis, int direction) {
  // O motor X estava com o sentido fisico invertido; Y e Z permanecem iguais.
  bool electricalForward = (axis == 'X') ? (direction < 0) : (direction > 0);
  digitalWrite(dirPin(axis), electricalForward ? HIGH : LOW);
  delayMicroseconds(10);
}

bool zLimitBlocks(int direction) {
  return limitBlocks('Z', direction);
}

void stopMotion() {
  mode = IDLE;
  remaining_steps = 0;
  last_activity_ms = millis();
}

// Para ao detectar o fim de curso e recua em sentido contrario.
// Durante o recuo, o botao que disparou o evento pode continuar pressionado;
// somente o limite oposto e verificado.
void beginLimitBackoff(bool fromZApproach) {
  int reverseDirection = -moving_direction;
  if (limitBlocks(moving_axis, reverseDirection) ||
      softLimitBlocks(moving_axis, reverseDirection)) {
    stopMotion();
    Serial.println(F("LIMIT BACKOFF_BLOCKED"));
    return;
  }

  backoff_from_z_approach = fromZApproach;
  moving_direction = reverseDirection;
  remaining_steps = LIMIT_BACKOFF_STEPS;
  moving_speed_sps = LIMIT_BACKOFF_SPEED_SPS;
  setDirection(moving_axis, moving_direction);
  mode = LIMIT_BACKOFF;
  Serial.println(F("LIMIT HIT - BACKOFF"));
}

void printPosition() {
  Serial.print(F("POS X=")); Serial.print(position_steps[0]);
  Serial.print(F(" Y=")); Serial.print(position_steps[1]);
  Serial.print(F(" Z=")); Serial.println(position_steps[2]);
}

void printLimits() {
  // TOP/BOTTOM sao mantidos para nao quebrar a leitura existente da GUI.
  Serial.print(F("LIMITS TOP="));
  Serial.print(zTopPressed() ? F("PRESSED") : F("FREE"));
  Serial.print(F(" BOTTOM="));
  Serial.print(zBottomPressed() ? F("PRESSED") : F("FREE"));
  Serial.print(F(" RAW_TOP=")); Serial.print(digitalRead(Z_NEG_LIMIT));
  Serial.print(F(" RAW_BOTTOM=")); Serial.print(digitalRead(Z_POS_LIMIT));
  Serial.print(F(" X_PLUS=")); Serial.print(xPositivePressed() ? F("PRESSED") : F("FREE"));
  Serial.print(F(" X_MINUS=")); Serial.print(xNegativePressed() ? F("PRESSED") : F("FREE"));
  Serial.print(F(" Y_PLUS=")); Serial.print(yPositivePressed() ? F("PRESSED") : F("FREE"));
  Serial.print(F(" Y_MINUS=")); Serial.print(yNegativePressed() ? F("PRESSED") : F("FREE"));
  Serial.print(F(" Z_PLUS=")); Serial.print(zPositivePressed() ? F("PRESSED") : F("FREE"));
  Serial.print(F(" Z_MINUS=")); Serial.println(zNegativePressed() ? F("PRESSED") : F("FREE"));
}

void startMove(char axis, long signedSteps, unsigned long speed) {
  if (!validAxis(axis) || signedSteps == 0 || !validSpeed((long)speed)) {
    Serial.println(F("ERR BAD_MOVE")); return;
  }
  if (mode != IDLE) { Serial.println(F("ERR BUSY")); return; }

  int direction = signedSteps > 0 ? 1 : -1;
  long steps = signedSteps > 0 ? signedSteps : -signedSteps;

  if (limitBlocks(axis, direction) || softLimitBlocks(axis, direction)) {
    Serial.println(F("LIMIT")); return;
  }

  enableDrivers();
  setDirection(axis, direction);
  moving_axis = axis;
  moving_direction = direction;
  remaining_steps = steps;
  moving_speed_sps = speed;
  mode = NORMAL_MOVE;
  Serial.println(F("ACK MOVE"));
}

void startJog(char axis, int direction, unsigned long speed) {
  if (!validAxis(axis) || !validSpeed((long)speed) ||
      (direction != 1 && direction != -1)) {
    Serial.println(F("ERR BAD_JOG")); return;
  }

  if (mode != IDLE) {
    if (mode == CONTINUOUS_JOG && axis == moving_axis &&
        direction == moving_direction) {
      moving_speed_sps = speed;
      last_jog_ms = millis();
      return;
    }
    Serial.println(F("ERR BUSY")); return;
  }

  if (limitBlocks(axis, direction) || softLimitBlocks(axis, direction)) {
    Serial.println(F("LIMIT")); return;
  }

  enableDrivers();
  setDirection(axis, direction);
  moving_axis = axis;
  moving_direction = direction;
  moving_speed_sps = speed;
  last_jog_ms = millis();
  mode = CONTINUOUS_JOG;
  Serial.println(F("ACK JOG"));
}

void startZApproach(long downSteps, unsigned long speed, long retractSteps) {
  if (downSteps <= 0 || retractSteps <= 0 || !validSpeed((long)speed)) {
    Serial.println(F("ERR BAD_Z_APPROACH")); return;
  }
  if (mode != IDLE) { Serial.println(F("ERR BUSY")); return; }

  // Z_APPROACH desce no sentido Z+. Somente o fim de curso Z+ confirma
  // o contato; o fim de curso Z- protege o sentido contrario.
  if (zPositivePressed()) {
    Serial.println(F("Z_APPROACH_READY LIMIT_BOTTOM")); return;
  }

  enableDrivers();
  moving_axis = 'Z';
  moving_direction = 1;
  moving_speed_sps = speed;
  remaining_steps = downSteps;
  setDirection('Z', 1);
  mode = Z_APPROACH_DOWN;
  Serial.println(F("ACK Z_APPROACH"));
}

void startZRetract(long steps, unsigned long speed) {
  if (steps <= 0 || !validSpeed((long)speed)) {
    Serial.println(F("ERR BAD_Z_RETRACT")); return;
  }
  if (mode != IDLE) { Serial.println(F("ERR BUSY")); return; }
  // Z_RETRACT sobe no sentido Z-. So o limite Z- bloqueia a subida;
  // se Z+ estiver pressionado no contato, subir continua permitido.
  if (zNegativePressed()) { Serial.println(F("LIMIT Z_TOP")); return; }

  enableDrivers();
  moving_axis = 'Z';
  moving_direction = -1;
  moving_speed_sps = speed;
  remaining_steps = steps;
  setDirection('Z', -1);
  mode = Z_RETRACT;
  Serial.println(F("ACK Z_RETRACT"));
}

void executeMotion() {
  if (mode == IDLE) return;

  // Recuo automatico: ignora o interruptor que acabou de ser acionado,
  // mas respeita o interruptor oposto para nao atravessar o outro limite.
  if (mode == LIMIT_BACKOFF) {
    if (limitBlocks(moving_axis, moving_direction) ||
        softLimitBlocks(moving_axis, moving_direction)) {
      stopMotion();
      backoff_from_z_approach = false;
      Serial.println(F("LIMIT BACKOFF_BLOCKED"));
      return;
    }

    pulseStep(moving_axis, moving_speed_sps);
    position_steps[axisIndex(moving_axis)] += moving_direction;
    remaining_steps--;
    if (remaining_steps <= 0) {
      bool wasZApproach = backoff_from_z_approach;
      stopMotion();
      backoff_from_z_approach = false;
      if (wasZApproach) Serial.println(F("Z_APPROACH_READY LIMIT_BOTTOM"));
      else Serial.println(F("LIMIT BACKOFF_DONE"));
    }
    return;
  }

  if (mode == CONTINUOUS_JOG) {
    if (millis() - last_jog_ms > JOG_TIMEOUT_MS) {
      stopMotion();
      Serial.println(F("JOG_TIMEOUT"));
      return;
    }

    if (limitBlocks(moving_axis, moving_direction)) {
      beginLimitBackoff(false);
      return;
    }
    if (softLimitBlocks(moving_axis, moving_direction)) {
      stopMotion();
      Serial.println(F("SOFT_LIMIT"));
      return;
    }

    pulseStep(moving_axis, moving_speed_sps);
    position_steps[axisIndex(moving_axis)] += moving_direction;
    return;
  }

  // Todos os seis botoes funcionam como fins de curso nos dois sentidos.
  // Ao atingir o limite durante MOVE/Z_APPROACH, para e inicia o recuo.
  if (limitBlocks(moving_axis, moving_direction)) {
    beginLimitBackoff(mode == Z_APPROACH_DOWN);
    return;
  }
  if (softLimitBlocks(moving_axis, moving_direction)) {
    stopMotion();
    Serial.println(F("SOFT_LIMIT"));
    return;
  }

  pulseStep(moving_axis, moving_speed_sps);
  position_steps[axisIndex(moving_axis)] += moving_direction;
  remaining_steps--;

  if (remaining_steps <= 0) {
    if (mode == Z_APPROACH_DOWN) {
      stopMotion();
      Serial.println(F("Z_APPROACH_READY MAX_STEPS"));
    } else if (mode == Z_RETRACT) {
      stopMotion();
      Serial.println(F("DONE Z_RETRACT"));
    } else {
      stopMotion();
      Serial.println(F("DONE"));
    }
  }
}

void zeroAxis(char axis) {
  if (axis == 'X') position_steps[0] = 0;
  else if (axis == 'Y') position_steps[1] = 0;
  else if (axis == 'Z') position_steps[2] = 0;
}

void handleCommand(String line) {
  line.trim();
  if (!line.length()) return;

  char buffer[100];
  line.toCharArray(buffer, sizeof(buffer));
  char* cmd = strtok(buffer, " \t");
  if (!cmd) return;

  if (!strcmp(cmd, "PING")) { Serial.println(F("PONG")); return; }

  if (!strcmp(cmd, "STATUS")) {
    Serial.print(F("STATUS MODE=")); Serial.println((int)mode); return;
  }

  if (!strcmp(cmd, "LIMITS")) { printLimits(); return; }
  if (!strcmp(cmd, "POS")) { printPosition(); return; }

  if (!strcmp(cmd, "ZERO")) {
    char* a = strtok(NULL, " \t");
    if (a && validAxis(a[0])) zeroAxis(a[0]);
    else if (!a) {
      position_steps[0] = 0;
      position_steps[1] = 0;
      position_steps[2] = 0;
    } else {
      Serial.println(F("ERR BAD_AXIS")); return;
    }
    Serial.println(F("OK ZERO")); return;
  }

  if (!strcmp(cmd, "MOVE")) {
    char* a = strtok(NULL, " \t");
    char* d = strtok(NULL, " \t");
    char* v = strtok(NULL, " \t");
    if (!a || !d || !v || !validAxis(a[0])) {
      Serial.println(F("ERR BAD_MOVE")); return;
    }
    startMove(a[0], atol(d), atol(v));
    return;
  }

  if (!strcmp(cmd, "JOG_START")) {
    char* a = strtok(NULL, " \t");
    char* d = strtok(NULL, " \t");
    char* v = strtok(NULL, " \t");
    if (!a || !d || !v || !validAxis(a[0])) {
      Serial.println(F("ERR BAD_JOG")); return;
    }
    long dValue = atol(d);
    if (dValue != 1 && dValue != -1) {
      Serial.println(F("ERR BAD_JOG_DIRECTION")); return;
    }
    startJog(a[0], (int)dValue, atol(v));
    return;
  }

  if (!strcmp(cmd, "JOG_STOP")) {
    if (mode == CONTINUOUS_JOG) stopMotion();
    Serial.println(F("OK JOG_STOP")); return;
  }

  if (!strcmp(cmd, "STOP")) {
    stopMotion();
    Serial.println(F("OK STOP")); return;
  }

  if (!strcmp(cmd, "Z_APPROACH")) {
    char* d = strtok(NULL, " \t");
    char* v = strtok(NULL, " \t");
    char* r = strtok(NULL, " \t");
    if (!d || !v || !r) {
      Serial.println(F("ERR BAD_Z_APPROACH")); return;
    }
    startZApproach(atol(d), atol(v), atol(r));
    return;
  }

  if (!strcmp(cmd, "Z_RETRACT")) {
    char* s = strtok(NULL, " \t");
    char* v = strtok(NULL, " \t");
    if (!s || !v) {
      Serial.println(F("ERR BAD_Z_RETRACT")); return;
    }
    startZRetract(atol(s), atol(v));
    return;
  }

  Serial.println(F("ERR UNKNOWN_COMMAND"));
}

void readSerial() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (input_line.length() > 0) {
        handleCommand(input_line);
        input_line = "";
      }
    } else if (input_line.length() < 95) {
      input_line += c;
    } else {
      input_line = "";
      Serial.println(F("ERR LINE_TOO_LONG"));
    }
  }
}

void setup() {
  pinMode(X_STEP, OUTPUT);
  pinMode(X_DIR, OUTPUT);
  pinMode(Y_STEP, OUTPUT);
  pinMode(Y_DIR, OUTPUT);
  pinMode(Z_STEP, OUTPUT);
  pinMode(Z_DIR, OUTPUT);
  pinMode(ENABLE_PIN, OUTPUT);

  // X/Y: botao pressionado fecha em GND (LOW); pull-up garante HIGH
  // estavel quando livre e evita entradas flutuantes bloqueando os motores.
  pinMode(X_POS_LIMIT, INPUT_PULLUP);
  pinMode(Y_POS_LIMIT, INPUT_PULLUP);
  pinMode(X_NEG_LIMIT, INPUT_PULLUP);
  pinMode(Y_NEG_LIMIT, INPUT_PULLUP);

  // Z: botao pressionado foi medido em HIGH; manter entrada sem pull-up
  // para nao inverter a leitura confirmada.
  pinMode(Z_POS_LIMIT, INPUT);
  pinMode(Z_NEG_LIMIT, INPUT);

  digitalWrite(X_STEP, LOW);
  digitalWrite(Y_STEP, LOW);
  digitalWrite(Z_STEP, LOW);
  digitalWrite(X_DIR, LOW);
  digitalWrite(Y_DIR, LOW);
  digitalWrite(Z_DIR, LOW);

  // Drivers inicialmente habilitados para compatibilidade com testes.
  digitalWrite(ENABLE_PIN, LOW);
  drivers_enabled = true;
  last_activity_ms = millis();

  Serial.begin(BAUD_RATE);
  Serial.println(F("Arduino pronto."));
  Serial.println(F("Z fisico = SLOT Z (D4/D7)."));
  Serial.println(F("LIMITES: X/Y PRESSED=LOW | Z PRESSED=HIGH"));
  Serial.println(F("Z+ = DESCIDA | Z- = SUBIDA"));
  Serial.println(F("Comandos: PING, STATUS, LIMITS, POS, MOVE, JOG_START, JOG_STOP, STOP, Z_APPROACH, Z_RETRACT"));
}

void loop() {
  readSerial();
  executeMotion();

  if (mode == IDLE && drivers_enabled &&
      millis() - last_activity_ms >= IDLE_DISABLE_MS) {
    disableDrivers();
  }
}
