# Kairo wiring plan — preliminary

This is the intended wiring schematic. Exact board revisions and pin assignments, power distribution and audio wiring must be checked against the purchased parts before assembly.

## System connections

```
[HP EliteDesk 800 G4 Mini]
  |-- DisplayPort -> active DP-to-VGA adapter -> Dell 21.5-inch monitor
  |-- USB -> reSpeaker Lite microphone array -> 4-ohm 5W speaker (output to verify)
  |-- USB -> ESP32 (data and board power)
      |-- I2C -> BH1750 + AHT20/BMP280
      |-- UART or GPIO (TBD) -> HLK-LD2410C presence sensor
      |-- GPIO (TBD) -> physical buttons and rotary encoders
      `-- GPIO (TBD) -> SN74AHCT125 buffer -> WS2812B-ECO LEDs (optional)
[LED 5V supply] -> strip + buffer power; common ground with ESP32 (TBD)
```

## Proposed I2C bus

Candidate ESP32 I2C pins are GPIO21 (SDA) and GPIO22 (SCL). SDA and SCL fan out in parallel to both modules; 3V3 and GND connect to their respective supply and ground pins. Confirm the actual board pinout and 3.3V-compatible pull-ups before wiring.

The acrylic mirror, frame, printed mounts, perfboard, fasteners and wall hardware are mechanical/support parts. The LED supply, fuse and wiring must be sized for the chosen strip length and current; the listed 5V 3A adapter has not been verified for the full strip. Radar power and pins, switch pull-ups, audio output and LED power protection remain to be specified.