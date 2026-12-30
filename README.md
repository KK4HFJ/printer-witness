# printer-witness

**OctoPrint knows what it sent to your 3D printer. It doesn't know whether the printer moved, or how warm and damp the air
around it is.** This project measures all three.

An ESP32-S3 on the printer reads three things, once a second:

| Reading | What it's for |
|---|---|
| **Vibration** | Is the printer really moving? If OctoPrint says "printing" and the frame has been still for about two minutes, you can get an email |
| **Temperature** | How warm is it around the printer? At 60 °C or more at the DS18B20, you can get an email |
| **Humidity** | How damp is the air? Damp filament can spoil a print |

All three can be drawn on [OctoPrint's temperature graph](#7-see-it-on-octoprints-graph-optional), above the nozzle and bed. A
small Python program next to OctoPrint compares the box's readings with what OctoPrint says, and that's where the emails start.
Humidity is only shown for now: nothing warns you when it's high.

It only watches. It can't start, pause or stop a print.

![The sensor and the ESP32 case on a Prusa MK3S+](images/on-the-printer.jpg)

## Status

- In use on one printer, a Prusa MK3S+, since December 23, 2026.
- In a stop test, the printer held still while OctoPrint still said it was printing. The email went out 1 minute 44 seconds
  after the printer stopped. The test is [included](stop-alert-test.gcode).
- That was with the sensor held on by a paper clip. It now has a printed mount, and the checker has learned the printer with
  it: still is mostly under 6.6 mg, and printing is mostly over 23.1.
- I repeated the stop test with the new mount on December 30. The email went out just under 2 minutes after the printer
  stopped, and a second one said when it was moving again.
- A long pause in a print, such as a filament change, will also send the email.
- Temperature and humidity have been on OctoPrint's graph since December 30, including during a print.
- It hasn't caught a real stall yet.

**New in sketch 0.2:** temperature and humidity from an SHTC3. Since December 30 it has been running on the real box together
with the GY-521, on the same two signal wires. All the readings come through, idle and during a print, and the vibration
sensor still gives its 200 readings a second.

## What it won't do

- It won't notice a print that has come loose, or a nozzle that has stopped laying down plastic. The printer still moves.
- **It is not a fire alarm or a safety device.** Don't leave a printer alone because this is watching it.

## How it works

![The box sends vibration, temperature and humidity to the checker, and OctoPrint sends its state. The checker reports to n8n, which sends the email. The readings can also go on OctoPrint's graph](images/how-it-works.png)

The box sends its readings over MQTT once a second:

- **Vibration:** it reads the sensor 200 times a second and sends one number, in mg, thousandths of a g. Gravity drops out in
  the math, so the sensor can sit at any angle.
- **Temperature:** in °C, from the DS18B20, the SHTC3 or both.
- **Humidity:** in percent, from the SHTC3.

The checker turns the vibration, the DS18B20's temperature and OctoPrint's state into one verdict:

| Verdict | What it means |
|---|---|
| agrees | The box sees what OctoPrint says |
| not moving | OctoPrint says printing and the heaters are up to temperature, but almost nothing has moved for 2 minutes. A filament change looks the same. The first movement after warming up gets 5 minutes |
| stray movement | Nothing is printing, but the frame moved for at least half of the last minute |
| hot | 60 °C or more at the temperature sensor. The box decides this itself |
| blind | A sensor, the box or OctoPrint isn't answering. This never counts as "not moving" |
| learning | It hasn't learned your printer yet, so it only records |

## What you need

- ESP32-S3 dev board with a USB socket marked COM or UART
- GY-521 module (MPU-6050 accelerometer)
- SHTC3 temperature and humidity sensor. The box works without it, but then there is no humidity
- DS18B20 temperature sensor, and a 4.7k resistor if its board doesn't have one
- OctoPrint on a Linux computer, such as a Raspberry Pi
- An MQTT broker, such as Mosquitto
- n8n, only if you want the emails. It's best on a different computer, so it can also tell you if the Pi goes down

**Printed parts for the MK3S+:** the sensor clip, ESP32 case and cap are
[on Printables](https://www.printables.com/model/1986796-snap-on-vibration-sensor-package-for-the-prusa-mk3). They have
their own license, which doesn't allow selling them.

## 1. Wire it

Unplug USB first. Everything runs on 3.3 volts.

![Wiring of the GY-521, the SHTC3 and the DS18B20 to the ESP32-S3](images/wiring.png)

| Part | Pin | ESP32-S3 |
|---|---|---|
| GY-521 | VCC | 3V3 |
| GY-521 | GND | GND |
| GY-521 | SDA | GPIO 8 |
| GY-521 | SCL | GPIO 9 |
| SHTC3 | + | 3V3 |
| SHTC3 | − | GND |
| SHTC3 | SDA | GPIO 8 |
| SHTC3 | SCL | GPIO 9 |
| DS18B20 | Red | 3V3 |
| DS18B20 | Black | GND |
| DS18B20 | Yellow | GPIO 4 |
| 4.7k resistor | Either end | GPIO 4 to 3V3 |

The SHTC3 shares all four wires with the GY-521, so each of those four pins needs a wire to both sensors. Each
sensor works without the other, but the checker needs the GY-521 and says "blind" without it.

The DS18B20 is still what sets off "hot". To build a box without one, change `NO_DS18B20` to `true` near the top of
`witness.ino`, and the SHTC3 does both jobs. "Hot" then means hot where the SHTC3 is.

Don't expect the two temperatures to match. On my bench the DS18B20, which sits in the case with the ESP32, reads about 2 °C
higher than the SHTC3. OctoPrint's graph shows the SHTC3 if there is one. The checker's record has the DS18B20.

Go by the labels on your own sensor, because pin order and wire colors vary. If the DS18B20 gets hot, it's in backward.
Unplug it right away.

## 2. Load the sketch

1. In the `witness` folder, copy `settings.example.h` to `settings.h`, and fill in your Wi-Fi and MQTT details. The ESP32
   needs a 2.4 GHz network.
2. In the Arduino IDE, install the PubSubClient and OneWire libraries.
3. Choose the board "ESP32S3 Dev Module". I set the flash mode to DIO.
4. Plug the cable into the socket marked COM or UART, and upload `witness.ino`.

`settings.h` holds your passwords, so don't post it anywhere. Git ignores it. A compiled `.bin` file can hold the passwords
too.

I used ESP32 Arduino core 3.3.12, PubSubClient 2.8 and OneWire 2.3.8.

To see it work, listen from any computer with the Mosquitto tools:

    mosquitto_sub -h 192.168.1.XXX -u lab -P its-password -t 'lab/witness/printer/#' -v

You should see a message like this every second:

    lab/witness/printer/now {"n":31,"shake":3.9,"sensor":"ok","samples":200,"temp":24.94,"hot":false,"air":23.73,"humidity":18.0,"up":54}

Pull the SDA wire off, and `shake` should change to `null`, never to zero. A dead sensor must not look like a still printer.
Without an SHTC3, `air` and `humidity` stay `null`.

## 3. Mount it

- Fix the GY-521 firmly to the frame with screws or a tight clip. Foam tape soaks up the movement.
- Keep the back of the GY-521 away from bare metal.
- Turn the printer off, and slide the carriage and bed through their full travel by hand. Nothing should touch the sensor or
  its wires.
- Keep the DS18B20 away from the heated parts. It's only good to 125 °C.
- Power the box from its own USB charger.

## 4. Let it learn your printer

The checker runs on the computer that runs OctoPrint. In OctoPrint, make a user that can only read status, sign in as that
user, and create an application key.

    git clone https://github.com/KK4HFJ/printer-witness.git
    cd printer-witness
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    cp .env.example .env
    chmod 600 .env
    nano .env
    .venv/bin/python check.py

It says "learning: recording only". Leave the printer on and untouched for at least 10 minutes, then print for well over an
hour. Stop the checker with Ctrl+C, then run:

    .venv/bin/python check.py learn

It finds the line between still and moving, and saves it in `limits.json`. If the two are too close, it says so and won't
guess. Move the sensor nearer the motors, or fix it more firmly, and record again.

`learn` reads everything in `history.csv`. If you move the sensor, rename `history.csv` and `limits.json` first, so old
readings don't mix with new ones. Learn from one good session, too. My printer passed on its first day's recording, but five
days of readings together came out too close to call.

Start the checker again. It should say "agrees: idle".

**To start it after every reboot,** leave it running with the printer idle, and run this from the same folder in a second
terminal. It needs systemd.

    sudo ./autostart.sh witness .

To undo it: `sudo ./autostart.sh remove witness`

## 5. Get an email (optional)

The checker can post its verdict to a web address at every change and once a minute. The [n8n folder](n8n/) has a workflow
that turns those into emails, with one when a problem starts and one when it ends.

n8n can run on the same computer, but a different one is better. If the Pi loses power, nothing on the Pi can tell you, so n8n
has to notice the silence.

## 6. Stop the printer on purpose

Test the alarm before you trust it. `stop-alert-test.gcode` homes the printer, lifts the nozzle, moves in the air for a little
over a minute, then holds still for 5 minutes. It uses no filament and heats the nozzle only to 40 °C.

- **It's written for a Prusa MK3S+.** On any other printer, check the homing command and every move against your bed first.
- Clear the bed.
- Stay beside the printer the whole time.

## 7. See it on OctoPrint's graph (optional)

![OctoPrint's Temperature tab, with vibration, enclosure temperature and humidity in the top half](images/octoprint-graph.png)

`octoprint/witness_graph.py` is a small OctoPrint plugin. It puts the box's temperature, humidity and vibration on the
Temperature tab, on their own scale above the nozzle and bed. Without an SHTC3, there is no humidity line.

It has been running with my Prusa MK3S+ on OctoPrint 2.0.3 since December 30, 2026, and all three lines work there,
idle and during a print. The picture is from a real print that day: humidity is teal, temperature is red and vibration is grey.
The vibration line jumps when the printer starts to move. The plugin also passed its checks on OctoPrint 1.11.8 with a
simulated printer.

Once the plugin has seen an SHTC3, the temperature line only ever shows that sensor. If the SHTC3 dies, the line stops instead
of switching to the DS18B20. If you take the SHTC3 off for good, stop OctoPrint, delete `shtc3_seen: true` under `witness_graph`
in its `config.yaml`, and start it again.

The plugin has to reach inside OctoPrint to stop a dead sensor from looking like a steady one, so check that a line still
stops after you update OctoPrint.

It needs two other plugins, and it all runs inside OctoPrint, so do this while the printer is idle:

1. Make a backup in OctoPrint's settings.
2. In the Plugin Manager, click **Get More**. OctoPrint may ask for your password again. Install **MQTT**
   (I used 0.8.20) and **Plotly Temp Graph** (0.1.11). Then install this one from its address:

       https://raw.githubusercontent.com/KK4HFJ/printer-witness/main/octoprint/witness_graph.py

3. Restart OctoPrint.
4. In the MQTT plugin's settings, enter your broker's address and login. A login that can only read `lab/witness/#` is enough.
   On the Topics tab, turn off "Activate event messages", "Activate progress messages" and "Activate temperature messages".
   On the Status & Last Will tab, turn off "Activate Last Will & Status publication". All four are on by default, and all four
   send messages, which a read-only login isn't allowed to do.
5. Restart OctoPrint once more. If the printer doesn't reconnect by itself, connect it.

To make a read-only login on a Mosquitto broker that uses a password file and an access list, add this to the access list:

    user octoprint
    topic read lab/witness/#

Then set its password with `mosquitto_passwd <your password file> octoprint`, and have Mosquitto reload its settings. Use a
new password, because OctoPrint keeps it in its settings and backups.

- The graph gets a new point whenever the printer reports its temperatures, and OctoPrint only keeps the recent ones.
- If a sensor or the box goes quiet, its line stops within about 10 seconds. When the readings return, a page that was open
  the whole time joins the two ends with a straight line. Those aren't readings: refresh the page to see the gap.
- To undo it, disable the three plugins and restart OctoPrint.

### Colored job buttons (optional)

`octoprint/job-button-colors` is a separate little plugin with nothing to do with the sensor. While a job is running, it makes
Print gray, Pause yellow and Cancel red, so it's harder to press the wrong one. It only changes colors: OctoPrint still decides
when each button works. I use it on OctoPrint 2.0.3.

To install it, give the Plugin Manager this address, then restart OctoPrint while the printer is idle:

    https://raw.githubusercontent.com/KK4HFJ/printer-witness/main/octoprint/job-button-colors/OctoPrint-JobButtonColors-1.0.0.zip

## MQTT topics

| Topic | What it carries |
|---|---|
| `lab/witness/printer/status` | `online` or `offline` |
| `lab/witness/printer/about` | What the box is and what it measures |
| `lab/witness/printer/now` | The readings, once a second |
| `lab/witness/printer/verdict` | The checker's verdict, once a second |

## Tests

    pip install pytest
    python -m pytest tests
    g++ -o shake_test tests/test_shake.cpp && ./shake_test

`bench/run_bench.py` tests a real board on the bench. **It erases the board**, after saving what was on it. It needs a special
build of the sketch, which takes its Wi-Fi details over USB instead of from a file:

    arduino-cli compile -b esp32:esp32:esp32s3:FlashMode=dio --build-property "compiler.cpp.extra_flags=-DBENCH" --output-dir build witness
    cp build/witness.ino.merged.bin bench/witness-bench.bin
    pip install pyserial esptool paho-mqtt
    python bench/run_bench.py --port COM5 bare
    python bench/run_bench.py --port COM5 sensors

`bare` needs only the board. `sensors` needs both sensors wired and you at the bench.

## License

The code is under the [MIT license](LICENSE). The printed parts and the photo are KK4HFJ's, under
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): share and change them for free with credit, but
don't sell them.
