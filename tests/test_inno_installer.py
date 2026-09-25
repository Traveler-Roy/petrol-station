from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "installer" / "PetrolStationApp.iss"


def test_inno_installer_supports_in_place_upgrade_without_touching_business_data():
    text = SCRIPT.read_text(encoding="utf-8")

    assert '#define MyAppId "{{5F445CC2-174E-4CF3-9859-92B7F92D7561}"' in text
    assert 'AppId={#MyAppId}' in text
    assert "UsePreviousAppDir=yes" in text
    assert "CloseApplications=force" in text
    assert "PrivilegesRequiredOverridesAllowed=dialog commandline" in text
    assert 'Source: "..\\deliverable\\PetrolStationApp\\*"' in text
    assert 'Name: "{autodesktop}\\{#MyAppName}"' in text
    assert "PETROL_STATION_HOME" not in text
    assert "Desktop\\PetrolStationApp" not in text


def test_inno_installer_targets_the_current_x64_windows_package():
    text = SCRIPT.read_text(encoding="utf-8")

    assert 'ArchitecturesAllowed=x64compatible' in text
    assert 'ArchitecturesInstallIn64BitMode=x64compatible' in text
    assert 'MinVersion=10.0' in text
    assert 'OutputBaseFilename=PetrolStationApp-Setup-{#MyAppVersion}' in text
