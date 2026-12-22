#!/system/bin/sh
for id in carplay.session projection.tbt enhanced.projection enhanced.projection.universal; do
    if [ -d "/data/nemesis/backup/$id" ]; then
        echo "Uninstall $id first (legacy backup exists)"
        exit 2
    fi
done
for app in HKMC_DiPO Iap2ServerApp HKMC_GPM HKMC_Navi_ExSL; do
    if ! sig=$(./bin/livepatch dexsig "/system/app/$app.odex" 2>/dev/null); then
        echo "$app.odex missing or not an odex"
        exit 3
    fi
    echo "$app.odex dexsig=$sig"
done
exit 0
