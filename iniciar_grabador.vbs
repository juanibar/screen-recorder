Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
batPath = fso.BuildPath(scriptDir, "iniciar_grabador.bat")

Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = scriptDir
' 0 = oculto, False = no esperar
sh.Run """" & batPath & """", 0, False