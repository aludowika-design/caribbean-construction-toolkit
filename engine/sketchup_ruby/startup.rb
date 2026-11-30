# Toolkit: file passed to SketchUp with  -RubyStartup <this file>.
# Loads builder.rb (next to this file, absolute path). Settings come from ENV or run_config.json.
base = File.dirname(File.expand_path(__FILE__))
cfg = File.join(base, 'run_config.json')
if (ENV['CA_SKETCHUP_SPEC'].nil? || ENV['CA_SKETCHUP_SPEC'].empty?) && File.file?(cfg)
  require 'json'
  c = JSON.parse(File.read(cfg))
  ENV['CA_SKETCHUP_SPEC'] = c['spec'].to_s
  ENV['CA_SKETCHUP_OUT'] = c['out'].to_s
  ENV['CA_SKETCHUP_KEEP_OPEN'] = '1' if c['keep_open']
end
load File.join(base, 'builder.rb')
