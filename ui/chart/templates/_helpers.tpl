{{/* Resource name: the release name, unless the umbrella (step 13) pins it (fullnameOverride: board). */}}
{{- define "ui.fullname" -}}
{{- default .Release.Name .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* The image reference; global.imageTag (the umbrella / CI's per-commit tag) wins over the chart's own tag. */}}
{{- define "ui.image" -}}
{{- printf "%s:%s" .Values.image.repository (default .Values.image.tag ((.Values.global | default dict).imageTag)) -}}
{{- end -}}
