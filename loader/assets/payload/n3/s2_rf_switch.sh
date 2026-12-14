#!/system/bin/sh
# s2_rf_switch.sh — 100% On-Device Volatile Analog RF Setup & Stock Revert
#
# Runs completely standalone inside DJI Goggles 3 (e3t_zv902) or Goggles N3 (e3t_zv300)
# with ZERO PC/USB host required and ZERO writes to /vendor or /system.
#
# Usage (on goggles):
#   /system/bin/sh /data/local/tmp/odji/s2_rf_switch.sh setup
#   /system/bin/sh /data/local/tmp/odji/s2_rf_switch.sh revert
#   /system/bin/sh /data/local/tmp/odji/s2_rf_switch.sh status
#
# Writes live popup progress to /data/local/tmp/odji/rf-popup.txt (STATE|PCT|LINE1|LINE2)
# which mod_sdr_view.so renders as a centered modal overlay inside dji_glasses.
#
# STRICTLY RECEIVE ONLY. 100% volatile RAM only — cancelling out or rebooting
# the goggles completely clears the analog image and restores stock DJI O4 RF.

ODJI_DIR="/data/local/tmp/odji"
VENDOR_ODJI="/vendor/odji"
if [ -x "$VENDOR_ODJI/die_probe" ]; then
    DIE_PROBE="$VENDOR_ODJI/die_probe"
else
    DIE_PROBE="/data/local/tmp/die_probe"
fi
if [ -x "$VENDOR_ODJI/s2_usb3_ctl" ]; then
    USB3_CTL="$VENDOR_ODJI/s2_usb3_ctl"
else
    USB3_CTL="/data/local/tmp/s2_usb3_ctl"
fi
POPUP_FILE="/data/local/tmp/odji/rf-popup.txt"
POPUP_TMP="/data/local/tmp/odji/rf-popup.tmp"
UART_LOG="/data/local/tmp/odji/lk-uart.log"
LOCK_DIR="/data/local/tmp/odji/rf-switch.lock"
LOG_FILE="$ODJI_DIR/rf-switch.log"

UART_PID=""
LOCK_HELD=0

mkdir -p "$ODJI_DIR" 2>/dev/null || true

log_msg() {
    printf '[rf-switch] %s\n' "$1" >> "$LOG_FILE" 2>/dev/null || true
    printf '[rf-switch] %s\n' "$1"
}

popup_set() {
    # $1=STATE (SETUP|REVERT|DONE|ERROR) $2=PCT $3=LINE1 $4=LINE2
    printf '%s|%s|%s|%s\n' "$1" "$2" "$3" "$4" > "$POPUP_TMP" 2>/dev/null || return 0
    mv -f "$POPUP_TMP" "$POPUP_FILE" 2>/dev/null || true
}

popup_clear() {
    rm -f "$POPUP_FILE" "$POPUP_TMP" 2>/dev/null || true
}

stop_uart_reader() {
    if [ -n "$UART_PID" ]; then
        kill "$UART_PID" 2>/dev/null || true
        wait "$UART_PID" 2>/dev/null || true
        UART_PID=""
    fi
}

cleanup_all() {
    stop_uart_reader
    if [ "${RF_RESTART_PENDING:-0}" = 1 ]; then
        setprop dji.sdrs_agent_service 1 2>/dev/null || log_msg "service restart request failed on exit"
    fi
    if [ "$LOCK_HELD" -eq 1 ]; then
        rm -rf "$LOCK_DIR" 2>/dev/null || true
        LOCK_HELD=0
    fi
}

trap 'cleanup_all' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

acquire_lock() {
    if mkdir "$LOCK_DIR" 2>/dev/null; then
        echo "$$" > "$LOCK_DIR/pid" 2>/dev/null || true
        LOCK_HELD=1
        return 0
    fi
    # Check for stale lock
    old_pid="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
    if [ -n "$old_pid" ] && ! kill -0 "$old_pid" 2>/dev/null; then
        rm -rf "$LOCK_DIR" 2>/dev/null || true
        if mkdir "$LOCK_DIR" 2>/dev/null; then
            echo "$$" > "$LOCK_DIR/pid" 2>/dev/null || true
            LOCK_HELD=1
            return 0
        fi
    fi
    log_msg "another rf-switch operation is already running (pid=$old_pid)"
    return 1
}

find_usb_devnode() {
    want_v="$1"
    want_p="$2"
    tries="$3" # each try = 250 ms
    i=0
    while [ "$i" -lt "$tries" ]; do
        for d in /sys/bus/usb/devices/*; do
            [ -f "$d/idVendor" ] || continue
            v="$(cat "$d/idVendor" 2>/dev/null || true)"
            p="$(cat "$d/idProduct" 2>/dev/null || true)"
            if [ "$v" = "$want_v" ] && [ "$p" = "$want_p" ]; then
                b="$(cat "$d/busnum" 2>/dev/null || true)"
                a="$(cat "$d/devnum" 2>/dev/null || true)"
                if [ -n "$b" ] && [ -n "$a" ]; then
                    printf '/dev/bus/usb/%03d/%03d\n' "$b" "$a"
                    return 0
                fi
            fi
        done
        usleep 250000 2>/dev/null || sleep 1
        i=$((i + 1))
    done
    return 1
}

pulse_gpio0_reset() {
    if [ ! -e /sys/class/gpio/gpio0/value ]; then
        echo 0 > /sys/class/gpio/export 2>/dev/null || true
        echo out > /sys/class/gpio/gpio0/direction 2>/dev/null || true
    fi
    echo 0 > /sys/class/gpio/gpio0/value 2>/dev/null || return 1
    usleep 30000 2>/dev/null || sleep 1
    echo 1 > /sys/class/gpio/gpio0/value 2>/dev/null || return 1
    return 0
}

uart_log_size() {
    stat -c %s "$UART_LOG" 2>/dev/null || echo 0
}

lk_start_uart() {
    rm -f "$UART_LOG"
    : > "$UART_LOG"
    stty -F /dev/ttyS1 921600 raw -echo -iuclc 2>/dev/null || true
    cat /dev/ttyS1 >> "$UART_LOG" 2>/dev/null &
    UART_PID=$!
    usleep 250000 2>/dev/null || sleep 1
}

lk_send_cmd() {
    cmd="$1"
    wait_us="${2:-200000}"
    off="$(uart_log_size)"
    printf '%s\r' "$cmd" > /dev/ttyS1 2>/dev/null || return 1
    usleep "$wait_us" 2>/dev/null || sleep 1
    tail -c "+$((off + 1))" "$UART_LOG" 2>/dev/null || true
}

lk_sync_prompt() {
    tries=0
    while [ "$tries" -lt 6 ]; do
        out="$(lk_send_cmd "" 250000)"
        case "$out" in
            *"]"*) return 0 ;;
        esac
        tries=$((tries + 1))
    done
    return 1
}

# Adaptive dump of a RAM range via LK `dw`. `dw ADDR N` prints N BYTES as
# 4 words/line, each line prefixed with its own 0x71xxxxxx address. We advance
# by the LAST address actually printed (+16), so coverage is gap-free no matter
# what byte count or internal cap dw honors. Drains UART per chunk by polling.
# Args: start_addr_dec end_addr_dec req_bytes out_file
lk_dump_range() {
    sa="$1"; ea="$2"; req="$3"; of="$4"
    : > "$of"
    addr="$sa"; idx=0; stuck=0
    # Derive the hex address prefix (high byte) so this works for any region
    # (l1c main 0x71xxxxxx AND l1c2 CP RAM 0x7302xxxx), not just 0x71.
    dpfx="$(printf '0x%02x' $(( (sa >> 24) & 0xff )))"
    while [ "$addr" -lt "$ea" ]; do
        hx="$(printf '0x%08x' "$addr")"
        before="$(uart_log_size)"
        printf 'dw %s %d\r' "$hx" "$req" > /dev/ttyS1 2>/dev/null || return 1
        stable=0; waited=0; last="$before"
        while [ "$stable" -lt 8 ] && [ "$waited" -lt 600 ]; do
            usleep 150000 2>/dev/null || sleep 1
            waited=$((waited + 1))
            cur="$(uart_log_size)"
            if [ "$cur" -eq "$last" ]; then stable=$((stable + 1)); else stable=0; fi
            last="$cur"
        done
        chunk="$(tail -c "+$((before + 1))" "$UART_LOG" 2>/dev/null)"
        printf '%s' "$chunk" >> "$of"
        lasthx="$(printf '%s' "$chunk" | grep -oE "${dpfx}[0-9a-f]{6}" | tail -1)"
        if [ -n "$lasthx" ]; then
            newaddr=$(( lasthx + 16 ))
            if [ "$newaddr" -le "$addr" ]; then
                stuck=$((stuck + 1)); newaddr=$(( addr + 256 ))
                [ "$stuck" -ge 6 ] && { log_msg "dump no-progress at $hx x$stuck, aborting"; return 1; }
            else
                stuck=0
            fi
            addr="$newaddr"
        else
            stuck=$((stuck + 1))
            [ "$stuck" -ge 5 ] && { log_msg "dump: no data at $hx x$stuck, aborting"; return 1; }
            addr=$(( addr + 256 ))
        fi
        idx=$((idx + 1))
        [ $((idx % 20)) -eq 0 ] && log_msg "l1c dump: addr=$(printf '0x%08x' "$addr") raw=$(stat -c %s "$of" 2>/dev/null)B"
    done
    log_msg "l1c dump complete: reached $(printf '0x%08x' "$addr") raw=$(stat -c %s "$of" 2>/dev/null)B"
}

wait_rf_service() {
    rf_tries=0
    while [ "$rf_tries" -lt 12 ]; do
        [ "$(getprop init.svc.dji_sdrs_agent)" = "$1" ] && return 0
        usleep 250000 2>/dev/null || sleep 1
        rf_tries=$((rf_tries + 1))
    done
    return 1
}

do_hw_revert() {
    rm -f /data/local/tmp/odji/sdr-canvas.bin /data/local/tmp/odji/sdr-canvas.tmp 2>/dev/null || true
    rf_old="$(find_usb_devnode 2ca3 1020 1)" || rf_old=""
    rf_error=""
    RF_RESTART_PENDING=1
    if ! setprop dji.sdrs_agent_service 0 || ! wait_rf_service stopped; then
        rf_error="service stop unconfirmed"
    else
        # Defer a pending signal until both edges of the reset pulse have run.
        rf_signal=0
        trap 'rf_signal=1' HUP INT TERM
        pulse_gpio0_reset || rf_error="reset failed"
        trap 'exit 130' INT
        trap 'exit 143' TERM
        trap 'exit 129' HUP
        if [ "$rf_signal" != 0 ]; then rf_error="reset interrupted"; fi
    fi
    usleep 300000 2>/dev/null || sleep 1
    if setprop dji.sdrs_agent_service 1 && wait_rf_service running; then
        RF_RESTART_PENDING=0
    else
        rf_error="$rf_error service restart unconfirmed"
    fi
    if [ -n "$rf_error" ]; then
        log_msg "RF revert failed: $rf_error"
        return 1
    fi
    rf_tries=0
    while [ "$rf_tries" -lt 56 ]; do
        rf_new="$(find_usb_devnode 2ca3 1020 1)" || rf_new=""
        if [ -n "$rf_new" ] && [ "$rf_new" != "$rf_old" ]; then
            sleep 1
            if [ "$(find_usb_devnode 2ca3 1020 1)" = "$rf_new" ] &&
               [ "$(getprop init.svc.dji_sdrs_agent)" = running ]; then
                log_msg "RF_RESET_CHECKED usb=$rf_new service=running video=unverified"
                return 0
            fi
        fi
        if [ -n "$rf_new" ]; then usleep 250000 2>/dev/null || sleep 1; fi
        rf_tries=$((rf_tries + 1))
    done
    log_msg "RF revert unconfirmed: no stable new USB node"
    return 1
}

cmd_status() {
    if [ -x "$USB3_CTL" ] && "$USB3_CTL" ping >/dev/null 2>&1; then
        echo "ANALOG_HOOKED"
        return 0
    fi
    if find_usb_devnode 2ca3 1020 1 >/dev/null 2>&1; then
        echo "USB_ONLINE_MODE_UNVERIFIED"
        return 0
    fi
    echo "OFFLINE"
    return 1
}

cmd_revert() {
    acquire_lock || return 1
    log_msg "=== REVERT to stock DJI O4 digital RF ==="
    popup_set "REVERT" "20" "REVERTING TO STOCK DIGITAL RF..." "STOPPING ANALOG RECEIVER"
    if do_hw_revert; then
        popup_set "DONE" "100" "RF RESET CHECKED" "VERIFY DIGITAL VIDEO"
        sleep 1
        popup_clear
        return 0
    fi
    popup_set "ERROR" "0" "RF REVERT UNCONFIRMED" "CHECK DIGITAL LINK"
    sleep 2
    popup_clear
    return 1
}

fail_and_revert() {
    reason="$1"
    log_msg "SETUP ERROR: $reason -> auto-reverting to stock"
    stop_uart_reader
    popup_set "ERROR" "0" "ANALOG RF SETUP FAILED" "AUTO-REVERTING TO STOCK DIGITAL RF..."
    do_hw_revert || log_msg "automatic RF recovery unconfirmed"
    sleep 2
    popup_clear
    return 1
}

n3_check() {
    n3_out="$(lk_send_cmd 'dw 0x73029c60 32' 300000)" || return 1
    n3_data="$(printf '%s\n' "$n3_out" | tr -d '\r' | sed -n '/^0x73029c[67]0:/ {s/[[:space:]]*$//;p;}')"
    [ "$n3_data" = "$1" ]
}
n3_profile_one() {
    [ "$prod" = e3t_zv300 ] || return 1
    n3_check '0x73029c60: ea00e9cd 7ba29906 0040eb01 8a832100
0x73029c70: f031981a 19e0f8be b2ff1c7f 2f037fc1' || return 1
    lk_send_cmd 'mw 0x73029c64 0x22019906' 200000 >/dev/null || return 1
    n3_check '0x73029c60: ea00e9cd 22019906 0040eb01 8a832100
0x73029c70: f031981a 19e0f8be b2ff1c7f 2f037fc1' || return 1
    log_msg "N3 L1C2: profile 1 call verified in RAM"
}

cmd_setup() {
    acquire_lock || return 1
    log_msg "=== SETUP volatile Analog RF image ==="

    # Fast path: hook already active in Sparrow2 RAM
    if [ -x "$USB3_CTL" ] && "$USB3_CTL" ping >/dev/null 2>&1; then
        log_msg "Sparrow2 analog RX hook already active"
        popup_set "DONE" "100" "ANALOG SOURCE READY" "VOLATILE RF IMAGE ALREADY ACTIVE"
        usleep 700000 2>/dev/null || sleep 1
        popup_clear
        return 0
    fi

    # Detect target goggles hardware profile
    prod="$(getprop ro.product.device 2>/dev/null || true)"
    case "$prod" in
        e3t_zv902)
            HOOK_BIN="$VENDOR_ODJI/s2_ap_hook_g3.bin"
            [ -f "$HOOK_BIN" ] || HOOK_BIN="$ODJI_DIR/s2_ap_hook_g3.bin"
            [ -f "$HOOK_BIN" ] || HOOK_BIN="/data/local/tmp/s2_ap_hook.bin"
            OMC_CHECK_ADDR="0x894"
            OMC_SLOT="0x898"
            EXPECTED_OMC="0000a625"
            L1C_CHECK_ADDR="0x71047084"
            PROFILE_NAME="Goggles 3"
            ;;
        e3t_zv300)
            HOOK_BIN="$ODJI_DIR/s2_ap_hook.bin"
            [ -f "$HOOK_BIN" ] || { log_msg "N3 receiver missing"; return 1; }
            OMC_CHECK_ADDR="0x88c"
            OMC_SLOT="0x890"
            EXPECTED_OMC="00028781"
            L1C_CHECK_ADDR="0x71047e3c"
            PROFILE_NAME="Goggles N3"
            ;;
        *)
            fail_and_revert "unsupported device: $prod"
            return 1
            ;;
    esac

    if [ ! -x "$DIE_PROBE" ]; then
        fail_and_revert "missing $DIE_PROBE"
        return 1
    fi
    if [ ! -f "$HOOK_BIN" ]; then
        fail_and_revert "missing $HOOK_BIN"
        return 1
    fi

    hook_sz="$(stat -c %s "$HOOK_BIN" 2>/dev/null || echo 0)"
    if [ "$hook_sz" -lt 256 ] || [ "$hook_sz" -gt 24576 ]; then
        fail_and_revert "invalid hook size: $hook_sz"
        return 1
    fi
    copy_sz=$(( (hook_sz + 4095) & ~4095 ))
    copy_hex="$(printf '0x%x' "$copy_sz")"
    log_msg "profile=$PROFILE_NAME ($prod) hook=$HOOK_BIN (${hook_sz}B -> $copy_hex)"

    popup_set "SETUP" "8" "SETTING UP ANALOG RF..." "STOPPING STOCK DIGITAL AGENT (RAM ONLY)"
    setprop dji.sdrs_agent_service 0 2>/dev/null || true
    usleep 600000 2>/dev/null || sleep 1

    popup_set "SETUP" "16" "SETTING UP ANALOG RF..." "RESETTING SPARROW2 TO BOOTROM"
    pulse_gpio0_reset || { fail_and_revert "gpio0 reset failed"; return 1; }
    br_node="$(find_usb_devnode 2ca3 0040 32)" || { fail_and_revert "BootROM 2ca3:0040 timeout"; return 1; }
    log_msg "BootROM at $br_node"

    popup_set "SETUP" "24" "SETTING UP ANALOG RF..." "LOADING SPARROW2 LK BOOTLOADER"
    out="$(DIE_PROBE_ALLOW_SEND=1 "$DIE_PROBE" "$br_node" brload /vendor/modem_firmware/sparrow2/bootarea.img 2>&1)"
    case "$out" in
        *"brload OK"*) ;;
        *) fail_and_revert "brload failed: $out"; return 1 ;;
    esac

    lk_node="$(find_usb_devnode 18d1 d00d 32)" || { fail_and_revert "LK 18d1:d00d timeout"; return 1; }
    log_msg "LK fastboot at $lk_node"

    popup_set "SETUP" "32" "SETTING UP ANALOG RF..." "SYNCING SPARROW2 LK CONSOLE"
    lk_start_uart
    lk_sync_prompt || { fail_and_revert "LK UART prompt sync failed"; return 1; }
    lk_send_cmd "mb 0x6110bcc9 0x57" 200000 >/dev/null

    # Stage all 12 stock images into volatile Sparrow2 RAM
    stage_idx=0
    for spec in \
        "modem-pub_key:/vendor/modem_firmware/sparrow2/bootarea.img" \
        "modem-sparrow-scp:/vendor/modem_firmware/sparrow2/scp.img" \
        "modem-sparrow-info:/cali/sdr/nvram/share_info.bin" \
        "modem-sparrow-amt:/cali/sdr/nvram/amt.bin" \
        "modem-sparrow-pwr:/vendor/modem_firmware/sparrow2/pwr.bin" \
        "modem-sparrow-cpnvram:/cali/sdr/nvram/cp_nvram.bin" \
        "modem-sparrow-rfnvram:/cali/sdr/nvram/rf_nvram.bin" \
        "modem-sparrow-ipc:/vendor/modem_firmware/sparrow2/ipc.bin" \
        "modem-sparrow-dsp:/vendor/modem_firmware/sparrow2/dsp.img" \
        "modem-sparrow-l1c:/vendor/modem_firmware/sparrow2/l1c.img" \
        "modem-sparrow-cp:/vendor/modem_firmware/sparrow2/cp.img" \
        "modem-sparrow-ap:/vendor/modem_firmware/sparrow2/ap.img"
    do
        stage_idx=$((stage_idx + 1))
        part="${spec%%:*}"
        img="${spec#*:}"
        pct=$((34 + stage_idx * 3))
        popup_set "SETUP" "$pct" "SETTING UP ANALOG RF..." "STAGING VOLATILE FIRMWARE ($stage_idx/12)"
        out="$(DIE_PROBE_ALLOW_SEND=1 "$DIE_PROBE" "$lk_node" fbflash "$part" "$img" 2>&1)"
        case "$out" in
            *OKAY*) ;;
            *) fail_and_revert "fbflash $part failed: $out"; return 1 ;;
        esac
    done
    log_msg "all 12 stock images staged"

    lk_sync_prompt || { fail_and_revert "LK prompt lost after staging"; return 1; }

    # L1C2 CP-RAM DUMP (gated): dump the N3 L1C2 idle-scan region (CP RAM ~0x7302axxx)
    # so we can locate the N3 equivalent of the G3 rx_state=2 continuous-RX mute-lock
    # (G3 signature faf1fbb2 at 0x7302a860, patches at 0x7302a710/798/79c/860/890).
    # RAM-only; reverts to stock after.
    if [ -f "$ODJI_DIR/L1C2_DUMP" ]; then
        s2s="${L1C2_DUMP_START:-$((0x73029000))}"
        s2e="${L1C2_DUMP_END:-$((0x7302c000))}"
        log_msg "=== L1C2_DUMP: start=$(printf '0x%08x' "$s2s") end=$(printf '0x%08x' "$s2e") ==="
        # quick reachability probe at the G3 lock address first
        probe="$(lk_send_cmd "dw 0x7302a860 4" 300000)"
        log_msg "L1C2 probe 0x7302a860: $(printf '%s' "$probe" | tr '\n' ' ' | tr -s ' ')"
        # low-bank reachability probes (trampoline targets: 0x1cc0c / 0x2974c / 0x2c744)
        for pa in 0x0001cc00 0x00029740 0x0002c740; do
            lp="$(lk_send_cmd "dw $pa 4" 300000)"
            log_msg "LOWBANK probe $pa: $(printf '%s' "$lp" | tr '\n' ' ' | tr -s ' ')"
        done
        lk_dump_range "$s2s" "$s2e" 256 "$ODJI_DIR/l1c2.raw"
        fail_and_revert "L1C2_DUMP done (reverting to stock)"
        return 1
    fi

    # L1C MAIN FULL DUMP (gated): calibrate dw throughput, then dump decrypted
    # l1c main (0x71000000, 313984 B = 78496 words) from LK RAM so we can locate
    # the N3 idle-scan mute routine offline. RAM-only; reverts after.
    if [ -f "$ODJI_DIR/L1C_FULL_DUMP" ]; then
        req="${L1C_DUMP_REQ:-4096}"
        start="${L1C_DUMP_START:-$((0x71000000))}"
        end="${L1C_DUMP_END:-$((0x7104d000))}"
        log_msg "=== L1C_FULL_DUMP: start=$(printf '0x%08x' "$start") end=$(printf '0x%08x' "$end") req=${req}B ==="
        lk_dump_range "$start" "$end" "$req" "$ODJI_DIR/l1c_main.raw"
        fail_and_revert "L1C_FULL_DUMP done (reverting to stock)"
        return 1
    fi

    # DIAGNOSTIC (gated): probe where the decrypted l1c sits in LK RAM. Reads a few
    # candidate addresses via LK `dw` so we can see if L1C main code (0x71000000) is
    # readable in the LK window (the AP hook can't reach it post-boot).
    if [ -f "$ODJI_DIR/LK_DUMP" ]; then
        log_msg "=== LK_DUMP: measure dw throughput (256 words, 8s) ==="
        r="$(lk_send_cmd "dw 0x71000000 256" 8000000)"
        log_msg "dw256 captured_chars=$(printf '%s' "$r" | wc -c) lines=$(printf '%s\n' "$r" | grep -c '0x71')"
        log_msg "=== LK_DUMP: fastboot getvar:all ==="
        gv="$(DIE_PROBE_ALLOW_SEND=1 "$DIE_PROBE" "$lk_node" fbgetvar 2>&1 | tr '\n' '|')"
        log_msg "getvar: $gv"
        log_msg "=== LK_DUMP: oem help ==="
        oh="$(DIE_PROBE_ALLOW_SEND=1 "$DIE_PROBE" "$lk_node" fboem "help" 2>&1 | tr '\n' '|')"
        log_msg "oem_help: $oh"
        fail_and_revert "LK_DUMP probe done (reverting to stock)"
        return 1
    fi

    popup_set "SETUP" "74" "SETTING UP ANALOG RF..." "VERIFYING & LOADING VOLATILE RX HOOK"
    pre="$(lk_send_cmd "dw $OMC_CHECK_ADDR 8" 250000)"
    if ! printf '%s' "$pre" | grep -qi "$EXPECTED_OMC"; then
        fail_and_revert "OMC slot check failed at $OMC_CHECK_ADDR (expected $EXPECTED_OMC): $pre"
        return 1
    fi

    out="$(DIE_PROBE_ALLOW_SEND=1 "$DIE_PROBE" "$lk_node" fbdownload "$HOOK_BIN" 2>&1)"
    case "$out" in
        *OKAY*) ;;
        *) fail_and_revert "fbdownload hook failed: $out"; return 1 ;;
    esac
    lk_sync_prompt || { fail_and_revert "LK prompt lost after fbdownload"; return 1; }

    lk_send_cmd "mc 0x61128000 0x51000 $copy_hex" 250000 >/dev/null
    lk_send_cmd "mw $OMC_SLOT 0x00051001" 200000 >/dev/null

    # Expand L1C calibrated Band 4 in volatile RAM to 5470.5-5969.5 MHz (RX only)
    popup_set "SETUP" "80" "SETTING UP ANALOG RF..." "EXPANDING 5.8 GHZ ANALOG RX BAND"
    pre_l1c="$(lk_send_cmd "dw $L1C_CHECK_ADDR 4" 250000)"
    if printf '%s' "$pre_l1c" | grep -qi "0a8009eb"; then
        if [ "$prod" = "e3t_zv902" ]; then
            lk_send_cmd "mw 0x71047078 0x00000000" 60000 >/dev/null
            lk_send_cmd "mw 0x71047084 0x0adf08ec" 60000 >/dev/null
            lk_send_cmd "mw 0x71047088 0x00537924" 60000 >/dev/null
            lk_send_cmd "mw 0x71047090 0x00000000" 60000 >/dev/null
            lk_send_cmd "mw 0x710493f4 0x00000888" 60000 >/dev/null
            lk_send_cmd "mw 0x710493f8 0x000008ec" 60000 >/dev/null
            lk_send_cmd "mw 0x71049408 0x01f40000" 60000 >/dev/null
            lk_send_cmd "mw 0x7104940c 0x02270000" 60000 >/dev/null
            # Lock G3 L1C2 idle scan state permanently in rx_state==2 (100% continuous 5.8 GHz RX,
            # eliminates 320ms/480ms mute window -> enables 50/60 FPS low-latency analog video!)
            pre_l1c2="$(lk_send_cmd "dw 0x7302a860 1" 200000)"
            if printf '%s' "$pre_l1c2" | grep -qi "faf1fbb2"; then
                lk_send_cmd "mw 0x7302a710 0x0a02f04f" 60000 >/dev/null
                lk_send_cmd "mw 0x7302a798 0xf04f1012" 60000 >/dev/null
                lk_send_cmd "mw 0x7302a79c 0x98260a02" 60000 >/dev/null
                lk_send_cmd "mw 0x7302a860 0x0a02f04f" 60000 >/dev/null
                lk_send_cmd "mw 0x7302a890 0xd10fa00e" 60000 >/dev/null
                log_msg "L1C2 continuous 5.8 GHz RX lock applied (rx_state=2 100%)"
            fi
        else
            lk_send_cmd "mw 0x71047e30 0x00000000" 60000 >/dev/null
            lk_send_cmd "mw 0x71047e3c 0x0adf08ec" 60000 >/dev/null
            lk_send_cmd "mw 0x71047e40 0x00537924" 60000 >/dev/null
            lk_send_cmd "mw 0x71047e48 0x00000000" 60000 >/dev/null
            lk_send_cmd "mw 0x7104b054 0x00000888" 60000 >/dev/null
            lk_send_cmd "mw 0x7104b058 0x000008ec" 60000 >/dev/null
            lk_send_cmd "mw 0x7104b064 0x00000064" 60000 >/dev/null
            lk_send_cmd "mw 0x7104b068 0x000001f4" 60000 >/dev/null
        fi
        log_msg "L1C Band 4 expanded to 5470.5-5969.5 MHz"
    else
        if [ "$prod" = e3t_zv300 ]; then
            fail_and_revert "N3 L1C mismatch"
            return 1
        fi
        log_msg "warning: L1C check mismatch at $L1C_CHECK_ADDR ($pre_l1c), continuing"
    fi

    # Full analog setup only. Never change live code in the already-active path.
    if [ "$prod" = e3t_zv300 ]; then
        n3_profile_one || { fail_and_revert "N3 L1C2: RAM check failed"; return 1; }
        # Keep2, N3 only. Boot-time RAM change with pre/post verification.
kcheck() {
    kout="$(lk_send_cmd 'dw 0x710383e0 32' 300000)" || return 1
    kdata="$(printf '%s\n' "$kout" | tr -d '\r' | sed -n '/^0x710383[ef]0:/ {s/[[:space:]]*$//;p;}')"
    log_msg "L1C readback $kdata"
    [ "$kdata" = "$1" ]
}
    kcheck '0x710383e0: 87468705 77119900 29027801 2104d015
0x710383f0: e9cd7001 e9cd5605 78008903 2191f240' || { fail_and_revert 'L1C original mismatch'; return 1; }
    lk_send_cmd 'mw 0x710383ec 0x2104d001' 200000 >/dev/null || { fail_and_revert 'keep2 write'; return 1; }
    kcheck '0x710383e0: 87468705 77119900 29027801 2104d001
0x710383f0: e9cd7001 e9cd5605 78008903 2191f240' || { fail_and_revert 'keep2 mismatch'; return 1; }
    log_msg "N3 L1C Keep2 verified in RAM"
    fi

    # Redirect data-partition tbb entries to stock AP boot path 0x6110bcd4
    popup_set "SETUP" "86" "SETTING UP ANALOG RF..." "BOOTING VOLATILE ANALOG RF IMAGE"
    for addr in 0x6110bcca 0x6110bccb 0x6110bccc 0x6110bccd 0x6110bcce 0x6110bcd0 0x6110bcd1; do
        lk_send_cmd "mb $addr 0x06" 60000 >/dev/null
    done

    DIE_PROBE_ALLOW_SEND=1 "$DIE_PROBE" "$lk_node" fbflash modem-sparrow-dsp /vendor/modem_firmware/sparrow2/dsp.img >/dev/null 2>&1 || true
    sleep 2
    stop_uart_reader

    node="$(find_usb_devnode 2ca3 1020 32)" || { fail_and_revert "hooked AP 2ca3:1020 timeout"; return 1; }
    log_msg "hooked AP enumerated 2ca3:1020 at $node"

    popup_set "SETUP" "92" "SETTING UP ANALOG RF..." "STARTING 5.8 GHZ RF FRONT-END"
    setprop dji.sdrs_agent_service 1 2>/dev/null || true
    sleep 3

    popup_set "SETUP" "96" "SETTING UP ANALOG RF..." "VERIFYING ANALOG RX LINK"
    tries=0
    while [ "$tries" -lt 10 ]; do
        if [ -x "$USB3_CTL" ] && "$USB3_CTL" ping >/dev/null 2>&1; then
            log_msg "SETUP OK: Sparrow2 volatile Analog RX online!"
            popup_set "DONE" "100" "ANALOG SOURCE READY" "VOLATILE RAM ONLY - REBOOT RESTORES STOCK"
            usleep 900000 2>/dev/null || sleep 1
            popup_clear
            return 0
        fi
        usleep 500000 2>/dev/null || sleep 1
        tries=$((tries + 1))
    done

    fail_and_revert "post-bringup ping failed"
    return 1
}

# Restart the stock dji_glasses UI with the AnalG3N mods (same as odji_analog_start.sh).
# Used after reverting to digital: the stock UI keeps a stale state after the Sparrow2
# reset (left sidebar dead, "Connection failed"), and the home wallpaper is only read
# at UI start. RAM-only: nothing under /system or /vendor is touched; reboot = stock.
cmd_ui_restart() {
    ODJI=/data/local/tmp/odji
    if [ ! -f "$ODJI/libodji_loader.so" ] || [ ! -f "$ODJI/mods/mod_display_hook.so" ]; then
        log_msg "ui-restart: mods missing, leaving UI as is"
        return 1
    fi
    log_msg "ui-restart: reloading dji_glasses with mods"
    setprop dji.glasses_service 0
    sleep 0.6
    pkill -x dji_glasses 2>/dev/null || true
    sleep 0.4
    rm -f "$ODJI/sdr-shm.bin" "$ODJI/sdr-canvas.bin" "$ODJI/analog-on"
    LD_PRELOAD=$ODJI/mods/mod_display_hook.so:$ODJI/mods/mod_input_guard.so:$ODJI/mods/mod_sounds.so:$ODJI/mods/mod_background.so:$ODJI/libodji_loader.so \
    ODJI_MODS_DIR=$ODJI/mods \
    ODJI_STATE_DIR=$ODJI \
    nohup /system/bin/dji_glasses -g -f >"$ODJI/ui.log" 2>&1 </dev/null &
    sleep 1
    if pidof dji_glasses >/dev/null 2>&1; then
        log_msg "ui-restart: OK"
        return 0
    fi
    # Mods UI did not come up: hand the UI back to stock init so the goggles never stay black.
    log_msg "ui-restart: modded UI failed, restoring stock dji_glasses"
    setprop dji.glasses_service 1
    return 1
}

case "${1:-status}" in
    setup)  cmd_setup ;;
    revert) cmd_revert ;;
    status) cmd_status ;;
    ui-restart) cmd_ui_restart ;;
    *)
        echo "Usage: $0 {setup|revert|status|ui-restart}" >&2
        exit 2
        ;;
esac
