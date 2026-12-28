#!/bin/bash

sleep 8

export DISPLAY=:0
export XAUTHORITY=/home/tristan/.Xauthority

cd /home/tristan/recordmate || exit 1

exec >> /home/tristan/recordmate/recordmate.log 2>&1

# Start RecordMate opnieuw na een crash. Netjes afgesloten (0) of
# gestopt met Ctrl+C (130) of kill (143) blijft gestopt.
while true; do
    /home/tristan/recordmate/venv/bin/python -u \
        /home/tristan/recordmate/src/app.py
    status=$?

    case $status in
        0|130|143) exit "$status" ;;
    esac

    echo "$(date '+%F %T') RecordMate is gestopt (code $status), herstart over 5 s."
    sleep 5
done
