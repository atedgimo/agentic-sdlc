{{/* Resource name: the release name, unless the umbrella (step 13) pins it (fullnameOverride: board). */}}
{{- define "ui.fullname" -}}
{{- default .Release.Name .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}
