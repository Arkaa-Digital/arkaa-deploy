{{- define "arkaa-runtime.labels" -}}
app.kubernetes.io/name: {{ .Values.name }}
app.kubernetes.io/part-of: arkaa
arkaa.io/customer: {{ .Values.customer | quote }}
arkaa.io/profile: {{ .Values.profile | quote }}
{{- end }}
