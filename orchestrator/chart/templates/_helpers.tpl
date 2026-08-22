{{/* Resource name: the release name (so `helm install orchestrator …` yields the plain names used elsewhere). */}}
{{- define "orchestrator.fullname" -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "orchestrator.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
app: {{ include "orchestrator.fullname" . }}
{{- end -}}

{{- define "orchestrator.selectorLabels" -}}
app: {{ include "orchestrator.fullname" . }}
{{- end -}}
