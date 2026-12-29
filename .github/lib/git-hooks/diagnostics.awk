# Print the warnings, suggestions and errors of the hooks that passed. hk reports those of a failed hook itself.
#
# hk writes "  hook – line" for each line of output, and "  hook – 3 files –  – command" before it.
BEGIN {
  separator = " – "
  level = "(suggestion|warn(ing)?|error)"
  levels = "(suggestions?|warnings?|errors?)"
  end = "([^a-z0-9_]|$)"
}

function diagnostic(text) {
  text = tolower(text)
  return text ~ "^[ \t]*(\\[|::|npm[ \t]+)?" level end \
    || text ~ "^[ \t]*[0-9][0-9]?:[0-9][0-9](am|pm)[ \t]+(wrn|err)" end \
    || text ~ "^[ \t]*(.*:)?[0-9]+(:[0-9]+)?[: \t]+" level end \
    || text ~ ":[ \t]*" level ":" \
    || text ~ "^[ \t]*(0[ \t]+" levels ",?[ \t]+(and[ \t]+)?)*[1-9][0-9]*[ \t]+" levels end
}

{ gsub(/\033\[[0-9;]*m/, "") }

/^✗ / { split(substr($0, length("✗ ") + 1), name, separator); failed[name[1]] = 1 }

/^hk WARN/ { hook[++count] = "hk"; finding[count] = $0 }

/^  / {
  at = index($0, separator)
  if (!at) next
  text = substr($0, at + length(separator))
  if (text ~ /^[0-9]+ files? –/ || !diagnostic(text)) next
  hook[++count] = substr($0, 3, at - 3)
  finding[count] = hook[count] ": " text
}

END { for (i = 1; i <= count; i++) if (!(hook[i] in failed)) print finding[i] }
