package main

import (
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"dragondive/launcher"
)

func psSingleQuote(s string) string {
	return "'" + strings.ReplaceAll(s, "'", "''") + "'"
}

func createShortcuts(installDir string) {
	exe := filepath.Join(installDir, "DragonDive.exe")
	ico := filepath.Join(installDir, "assets", "DragonDive.ico") + ",0"
	ps := fmt.Sprintf(`
$sh = New-Object -ComObject WScript.Shell
foreach ($dir in @($sh.SpecialFolders('Desktop'), $sh.SpecialFolders('Programs'))) {
  if ($dir) {
    $lnk = $sh.CreateShortcut((Join-Path $dir 'DragonDive.lnk'))
    $lnk.TargetPath = %s
    $lnk.WorkingDirectory = %s
    $lnk.IconLocation = %s
    $lnk.Description = 'DragonDive — Real-Time Voice & Vision Desktop + Phone Agent'
    $lnk.Save()
  }
}
`, psSingleQuote(exe), psSingleQuote(installDir), psSingleQuote(ico))
	_ = exec.Command("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps).Run()
}

func main() {
	extractOnly := flag.String("extract-to", "", "Extract payload to directory without launching (for testing/CI)")
	noShortcut := flag.Bool("no-shortcut", false, "Skip Desktop/Start Menu shortcut creation")
	phone := flag.Bool("phone", false, "Launch in Android Phone ADB mode after install")
	flag.Parse()

	installDir := *extractOnly
	if installDir == "" {
		var err error
		installDir, err = launcher.ResolveInstallDir()
		if err != nil {
			fmt.Fprintf(os.Stderr, "[DragonDive] Cannot resolve install dir: %v\n", err)
			os.Exit(1)
		}
	}

	fmt.Printf("==> Installing DragonDive into %s ...\n", installDir)
	count, err := launcher.ExtractZipSafely(embeddedPayload, installDir, "DragonDive-Windows/")
	if err != nil {
		fmt.Fprintf(os.Stderr, "[DragonDive] Extraction failed: %v\n", err)
		os.Exit(1)
	}
	fmt.Printf("[OK] Extracted %d files.\n", count)

	if *extractOnly != "" {
		return
	}

	if !*noShortcut {
		createShortcuts(installDir)
	}

	exe := filepath.Join(installDir, "DragonDive.exe")
	args := []string{}
	if *phone {
		args = append(args, "--phone")
	}
	fmt.Println("==> Launching DragonDive...")
	cmd := exec.Command(exe, args...)
	cmd.Dir = installDir
	if err := cmd.Start(); err != nil {
		fmt.Fprintf(os.Stderr, "[DragonDive] Failed to launch %s: %v\n", exe, err)
		os.Exit(1)
	}
}
