# Removes the scheduled task. Your files, sign-in and history are left in place.
Unregister-ScheduledTask -TaskName "YTAutoComment" -Confirm:$false
Write-Host "Scheduled task 'YTAutoComment' removed."
