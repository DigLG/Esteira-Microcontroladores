#include <Ultrasonic.h>
// 12V

#define pino_trigger 9
#define pino_echo 10

// Inicializa o sensor nos pinos definidos acima
Ultrasonic ultrasonic(pino_trigger, pino_echo);

// Estados do ciclo da esteira:
// 0 = Parado / Aguardando PLAY
// 1 = Indo ate a camera
// 2 = Parado na camera aguardando identificacao e retirada pela garra
int etapa = 0;
bool pausarAposCiclo = false;

void setup() {
  pinMode(5, OUTPUT);
  pinMode(6, OUTPUT);
  pararEsteira();
  Serial.begin(9600);
  Serial.println("READY");
}

void velocidade() {
  digitalWrite(5, LOW);
  digitalWrite(6, HIGH);
}

// Função para parar a esteira
void pararEsteira() {
  digitalWrite(5, LOW);
  digitalWrite(6, LOW);
}

// Função para ler a distância em centímetros do sensor ultrassônico
float lerDistanciaCm() {
  long microsec = ultrasonic.timing();
  return ultrasonic.convert(microsec, Ultrasonic::CM);
}

// Função para processar os comandos recebidos via Serial
void processarComandos() {
  while (Serial.available() > 0) {
    String texto = Serial.readStringUntil('\n');
    texto.trim();
    if (texto == "PLAY") {
      pausarAposCiclo = false;
      if (etapa == 0) {
        etapa = 1;
        Serial.println("STATE:PLAYING");
      }
    } else if (texto == "PAUSE") {
      // Conclui o ciclo atual e para antes de iniciar o proximo
      if (etapa != 0) {
        pausarAposCiclo = true;
        Serial.println("STATE:PAUSING");
      }
    } else if (texto == "STOP") {
      // Interrupcao imediata e completa
      pausarAposCiclo = false;
      pararEsteira();
      etapa = 0;
      Serial.println("STATE:STOPPED");
    }
  }
}

void loop() {
  processarComandos();

  if (etapa == 0) {
    pararEsteira();
    delay(50);
    return;
  }

  float cmMsec = lerDistanciaCm();

  if (etapa == 1) {
    if (cmMsec > 25 || cmMsec <= 1.0) {
      velocidade();
      Serial.print("Distancia em cm: ");
      Serial.println(cmMsec);
      delay(150);
    } else {
      pararEsteira();
      Serial.println("EVENT:CHEGOU_CAMERA");
      etapa = 2;
    }
  } else if (etapa == 2) {
    pararEsteira();
    if (pausarAposCiclo) {
      pausarAposCiclo = false;
      etapa = 0;
      Serial.println("STATE:PAUSED");
    } else {
      etapa = 1;
    }
    delay(800)
  } else {
      delay(50);
  }
}
