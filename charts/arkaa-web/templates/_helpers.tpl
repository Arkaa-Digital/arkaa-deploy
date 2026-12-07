{{- define "arkaa-web.labels" -}}
app.kubernetes.io/name: {{ .Values.name }}
app.kubernetes.io/part-of: arkaa
arkaa.io/customer: {{ .Values.customer | quote }}
{{- end }}
