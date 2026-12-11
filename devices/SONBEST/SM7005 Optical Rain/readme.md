# SONBEST SM7005 Optical Rain Sensor

As best as I can tell, SONBEST is the 'brand' but the company is `Dongguan Yilin Trading Co`... if the [user manual](./AliExpress%20-%20UserManual.pdf) from the from the [Ali Express Listing](https://www.aliexpress.us/item/3256809139412350.html) is correct.

In either case, the model seems to be `SM7005`.

The seller provided me with:

- [`Test Software RV1000.zip`](./Test%20Software%20RV1000.zip)
- [`SM7005_Chinese.pdf`](./SM7005_Chinese.pdf)
- [`SM7005_English.pdf`](./SM7005_English.pdf)

Pulling a few unique strings from the manuals turned up `https://www.sonbus.com/upload/pdf/SM7005.pdf` which seems to be a more up-to-date version of the datasheet.

## Teardown

The top half of the body screws off so it's not difficult to get in.

Board is conformally coated and this isn't a destructive teardown so this is as far as I went.

Two small screws on the side with a small DC voltage across them; presumably rain shorts this to indicate precipitation is happening and engage the optical sensor?

![Opened SM7005 housing with the optical cover removed and circuit board exposed](./_docs/td01.webp)

![Side view of the exposed circuit board and the two screws on the sensor housing](./_docs/td02.webp)

## Bench test over RS-485

The [SM7005 manual](./SM7005.pdf#page=4) shows:

| wire   | purpose |
| ------ | ------- |
| red    | V+      |
| green  | V−      |
| yellow | RS-485+ |
| blue   | RS-485− |

It specifies a 9–24 V DC, 1 A supply but did work with a cheap USB powered RS485 device so you can probably power this with as little as 5V.

Run these from this directory. The defaults are `/dev/ttyUSB0`, address 1, and 9600 baud (8N1).

```sh
uv run poc.py read
uv run poc.py read --watch
uv run poc.py --port /dev/ttyUSB1 --debug read
uv run poc.py discover
uv run poc.py config
```

The `read` command prints accumulated rainfall in millimeters and the raw register value.
The rainfall example on page 3 specifies 10 counts per millimeter and says the total resets on power-up. Use `discover` with one sensor connected and the correct baud rate.

Pass `--baud` before the command if the sensor uses a different rate.

### Configuration writes

Address and baud changes take effect immediately. Use the updated settings in subsequent commands.

```sh
uv run poc.py set-address 2
uv run poc.py --address 2 set-baud 38400
uv run poc.py --address 2 --baud 38400 config
```

The manual also describes a signed correction register at `0x006B`. If your unit supports it, use `correction` to read it or `correction -100` to write it. The script reports the correction in raw counts.
