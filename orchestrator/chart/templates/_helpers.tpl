{{/* Resource name: the release name (so `helm install orchestrator …` yields the plain names used elsewhere);
     fullnameOverride pins it under the umbrella chart (step 13), where the release is the environment. */}}
{{- define "orchestrator.fullname" -}}
{{- default .Release.Name .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* The agents' namespace: explicit value, else the release namespace (the umbrella co-locates them). */}}
{{- define "orchestrator.agentsNamespace" -}}
{{- default .Release.Namespace .Values.rbac.agentsNamespace -}}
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
