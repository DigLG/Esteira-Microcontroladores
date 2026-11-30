#include <meArm.h>

meArm arm(
   180, 0, -pi/2, pi/2,    // ângulos da base 
   135, 45, pi/4, 3*pi/4,  // ângulos do ombro 
   180, 90, 0, -pi/2,      // ângulos do cotovelo 
   30, 0, pi/2, 0          // ângulos da garra 
);

void setup() {
    arm.begin(12, 11, 10, 9);
}

void goToObject(int objectCoordinates[4][2]) {
    int centerX = (objectCoordinates[0][0] + objectCoordinates[3][0]) / 2;
    int centerY = (objectCoordinates[0][1] + objectCoordinates[3][1]) / 2;

    arm.goDirectlyTo(centerX, centerY, 0);
}

void goToDropOffLocation(String state) {
    int x, y;
    if (state == "confirmar") {
        x = 100;
        y = 100;
    } else if (state == "cancelar") {
        x = 200;
        y = 200;
    } else if (state == "repetir") {
        x = 300;
        y = 300;
    } else return;

    arm.goDirectlyTo(x, y, 0);
}

void onObjectDetected(int objectCoordinates[4][2], String state) {
    arm.openGripper();
    goToObject(objectCoordinates);
    arm.closeGripper();
    goToDropOffLocation(state);
    arm.openGripper();
}
