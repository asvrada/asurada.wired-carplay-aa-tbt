#!/system/bin/sh
for id in carplay.session projection.tbt enhanced.projection enhanced.projection.universal; do
    if [ -d "/data/nemesis/backup/$id" ]; then
        echo "Uninstall $id first (legacy backup exists)"
        exit 2
    fi
done
for app in HKMC_DiPO Iap2ServerApp HKMC_Navi_ExSL; do
    if ! ./bin/livepatch dexsig "/system/app/$app.odex" >/dev/null 2>&1; then
        echo "$app.odex missing or not an odex"
        exit 3
    fi
done
exit 0
