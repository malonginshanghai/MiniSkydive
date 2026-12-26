package main

import (
	"flag"
	"os"
	"path/filepath"

	"dragondive/launcher"
)

func main() {
	phone := flag.Bool("phone", false, "Start DragonDive targeting Android Phone over ADB")
	port := flag.Int("port", launcher.DefaultPort, "Local DragonDive brain port")
	flag.Parse()

	exePath, err := os.Executable()
	if err != nil {
		showWindowsError("Unable to locate DragonDive executable path.")
		os.Exit(1)
	}
	rootDir := filepath.Dir(exePath)
	if err := launcher.LaunchApp(rootDir, *phone, *port); err != nil {
		showWindowsError("DragonDive launch error:\n" + err.Error())
		os.Exit(1)
	}
}
