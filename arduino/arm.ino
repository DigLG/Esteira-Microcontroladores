#include <meArm.h>

meArm arm(
   180, 0, -pi/2, pi/2,    // ângulos da base 
   135, 45, pi/4, 3*pi/4,  // ângulos do ombro 
   180, 90, 0, -pi/2,      // ângulos do cotovelo 
   30, 0, pi/2, 0          // ângulos da garra 
);

void setup() {
    arm.begin(12, 11, 10, 9);

    Serial1.begin(9600);
}

void loop() {
    if (Serial1.available() > 0) {
        String input = Serial1.readStringUntil('\n');
        input.trim();

        if (input.startsWith("qr_code=")) {
            String state = input.substring(String("qr_code=").length(), input.indexOf('.'));
            String coordinatesString = input.substring(input.indexOf('[') + 1, input.lastIndexOf(']'));

            int objectCoordinates[4][2];
            for (int i = 0; i < 4; i++) {
                String vectorString = coordinatesString.substring(coordinatesString.indexOf('[') + 1, coordinatesString.indexOf(']'));

                objectCoordinates[i][0] = vectorString.substring(0, vectorString.indexOf(',')).toInt();
                objectCoordinates[i][1] = vectorString.substring(vectorString.indexOf(',') + 1).toInt();

                if (i < 3) coordinatesString = coordinatesString.substring(coordinatesString.indexOf(']') + 1);
            }

            onObjectDetected(objectCoordinates, state);
        }
    }
}

void goToObject(int objectCoordinates[4][2]) {
    int centerX = (objectCoordinates[0][0] + objectCoordinates[3][0]) / 2;
    int centerY = (objectCoordinates[0][1] + objectCoordinates[3][1]) / 2;

    arm.gotoPoint(centerX, centerY, 60);
}

void goToDropOffLocation(String state) {
    int x, y;
    if (state == "confirmar") {
        x = -100;
        y = 100;
    } else if (state == "cancelar") {
        x = 0;
        y = 100;
    } else if (state == "repetir") {
        x = 100;
        y = 100;
    } else return;

    arm.gotoPoint(x, y, 60);
}

void onObjectDetected(int objectCoordinates[4][2], String state) {
    arm.openGripper();
    goToObject(objectCoordinates);
    delay(500);
    arm.closeGripper();
    delay(500);
    goToDropOffLocation(state);
    delay(500);
    arm.openGripper();
}
