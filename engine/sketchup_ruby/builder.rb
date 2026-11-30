# Toolkit SketchUp builder  --  DRAFT: concept geometry, not for construction.
#
# Reads a LOWERED drawing spec (JSON made by `ca sketchup ruby|run`) from ENV['CA_SKETCHUP_SPEC'],
# builds it with the SketchUp Ruby API, saves <out>/<name>.skp, exports a PNG and a .dae,
# writes <out>/done.json BEFORE quitting SketchUp, then quits.
#
# Safety: reads only the spec file; writes only inside ENV['CA_SKETCHUP_OUT']; no network;
# no eval of spec strings; one failing object never stops the model (errors go to done.json).
# NOT YET TESTED IN REAL SKETCHUP (only against engine/sketchup_ruby/mock_sketchup.rb).

require 'json'
require 'fileutils'
require 'time'

module CASketchupBridge
  FORMAT = 'constructai-sketchup-lowered'

  class Builder
    def initialize(spec_path, out_dir)
      @spec_path = File.expand_path(spec_path)
      @out = File.expand_path(out_dir)
      @errors = []
      @warnings = []
      @counts = Hash.new(0)
      @mats = {}
      @layers = {}
      @files = {}
      @started = Time.now.utc
    end

    # ------------------------------------------------------------------ main flow
    def run
      FileUtils.mkdir_p(@out)
      @spec = JSON.parse(File.read(@spec_path))
      raise "spec format must be #{FORMAT} (run `ca sketchup ruby` first)" unless @spec['format'] == FORMAT
      @name = @spec['name'].to_s.gsub(/[^A-Za-z0-9_\-]/, '_')[0, 63]
      raise 'empty model name' if @name.empty?
      @model = Sketchup.active_model
      raise 'no active SketchUp model' unless @model
      prepare_model
      @model.start_operation('Toolkit build', true)
      begin
        build_materials
        (@spec['nodes'] || []).each { |n| build_node(@model.entities, n, 0) }
        set_description
        build_scenes
      ensure
        @model.commit_operation
      end
      save_and_export
    rescue StandardError => e
      @errors << { 'object' => '(builder)', 'error' => "#{e.class}: #{e.message}" }
    ensure
      finish
    end

    # ------------------------------------------------------------------ model setup
    def prepare_model
      ents = @model.entities
      ents.clear! if ents.count > 0
      begin
        @model.options['UnitsOptions']['LengthUnit'] = 4 # metres (cosmetic)
      rescue StandardError
        @warnings << 'could not set model length unit to metres'
      end
    end

    def build_materials
      (@spec['materials'] || {}).each do |name, d|
        begin
          m = @model.materials.add(name)
          r, g, b = d['rgb']
          m.color = Sketchup::Color.new(r.to_i, g.to_i, b.to_i)
          a = d['alpha'].to_f
          m.alpha = a if a > 0 && a < 1.0
          @mats[name] = m
          @counts['materials'] += 1
        rescue StandardError => e
          @errors << { 'object' => "material #{name}", 'error' => "#{e.class}: #{e.message}" }
        end
      end
    end

    def layer_for(name)
      return nil if name.nil?
      @layers[name] ||= begin
        l = @model.layers.add(name)
        @counts['layers'] += 1
        l
      end
    end

    def set_description
      @model.description = @spec['description'].to_s if @spec['description']
    rescue StandardError => e
      @warnings << "description: #{e.message}"
    end

    # ------------------------------------------------------------------ geometry
    def pt(a)
      Geom::Point3d.new(a[0].to_f.m, a[1].to_f.m, a[2].to_f.m)
    end

    def decorate(ent, node)
      ent.name = node['name'] if node['name'] && ent.respond_to?(:name=)
      ent.layer = layer_for(node['layer']) if node['layer']
      if node['material']
        m = @mats[node['material']]
        raise "unknown material #{node['material']}" unless m
        ent.material = m
      end
    end

    def build_node(ents, node, depth)
      kind = node['kind']
      grp = nil
      raise 'groups nested too deep' if depth > 12
      begin
        case kind
        when 'group'
          grp = ents.add_group
          decorate(grp, node)
          @counts['groups'] += 1
          (node['children'] || []).each { |c| build_node(grp.entities, c, depth + 1) }
        when 'prism'
          grp = ents.add_group
          decorate(grp, node)
          build_prism(grp, node)
          @counts['groups'] += 1
          @counts['prisms'] += 1
        when 'mesh'
          grp = ents.add_group
          decorate(grp, node)
          build_mesh(grp, node)
          @counts['groups'] += 1
          @counts['meshes'] += 1
        when 'text'
          t = ents.add_text(node['text'].to_s, pt(node['point']))
          t.layer = layer_for(node['layer']) if node['layer']
          @counts['texts'] += 1
        else
          raise "unknown node kind #{kind.inspect}"
        end
      rescue StandardError => e
        @errors << { 'object' => (node['name'] || kind).to_s, 'kind' => kind.to_s,
                     'error' => "#{e.class}: #{e.message}" }
        begin
          grp.erase! if grp && grp.valid? && kind != 'group'
        rescue StandardError
          nil
        end
      end
    end

    def build_prism(grp, node)
      z0 = node['z0'].to_f
      h = node['height'].to_f
      pts = node['footprint'].map { |p| Geom::Point3d.new(p[0].to_f.m, p[1].to_f.m, z0.m) }
      face = grp.entities.add_face(pts)
      raise 'add_face returned nil (degenerate footprint?)' if face.nil?
      face.reverse! if face.normal.z < 0 # we want the face to look up, then pushpull(+h) goes up
      face.pushpull(h.m)
      # Defensive check of the push direction (unverified in real SketchUp): if the solid ended up
      # below z0 instead of above, lift it by h.
      top = grp.bounds.max.z.to_m
      if top < z0 + h - 0.005
        grp.transform!(Geom::Transformation.translation(Geom::Vector3d.new(0, 0, h.m)))
        @warnings << "#{node['name']}: pushpull direction corrected"
      end
    end

    def build_mesh(grp, node)
      verts = node['vertices']
      node['faces'].each do |f|
        pts = f.map { |i| pt(verts[i]) }
        face = grp.entities.add_face(pts)
        raise 'add_face returned nil for a mesh face' if face.nil?
      end
    end

    def build_scenes
      view = @model.active_view
      (@spec['scenes'] || []).each do |s|
        begin
          cam = Sketchup::Camera.new(pt(s['eye']), pt(s['target']), Geom::Vector3d.new(0, 0, 1))
          view.camera = cam
          @model.pages.add(s['name'].to_s)
          @counts['scenes'] += 1
        rescue StandardError => e
          @errors << { 'object' => "scene #{s['name']}", 'error' => "#{e.class}: #{e.message}" }
        end
      end
      begin
        first = @model.pages[0]
        @model.pages.selected_page = first if first
      rescue StandardError
        nil
      end
    end

    # ------------------------------------------------------------------ files (only inside @out)
    def out_path(basename)
      full = File.expand_path(File.join(@out, basename))
      raise "refusing to write outside output folder: #{full}" unless full.start_with?(@out + File::SEPARATOR)
      full
    end

    def save_and_export
      skp = out_path("#{@name}.skp")
      begin
        @model.save(skp)
        @files['skp'] = skp if File.exist?(skp)
      rescue StandardError => e
        @errors << { 'object' => '(save)', 'error' => "#{e.class}: #{e.message}" }
      end
      ex = @spec['export'] || {}
      if ex['png'] != false
        begin
          png = out_path("#{@name}.png")
          view = @model.active_view
          view.zoom_extents if (@spec['scenes'] || []).empty?
          view.write_image({ :filename => png, :width => (ex['width'] || 1920).to_i,
                             :height => (ex['height'] || 1080).to_i, :antialias => true })
          @files['png'] = png if File.exist?(png)
          @warnings << 'PNG not written (SketchUp window may need focus)' unless @files['png']
        rescue StandardError => e
          @warnings << "png export failed: #{e.class}: #{e.message}"
        end
      end
      if ex['dae'] != false
        begin
          dae = out_path("#{@name}.dae")
          ok = begin
            @model.export(dae, { :triangulated_faces => true })
          rescue StandardError
            @model.export(dae, false)
          end
          @files['dae'] = dae if File.exist?(dae)
          @warnings << "dae export returned #{ok.inspect} and no file" unless @files['dae']
        rescue StandardError => e
          @warnings << "dae export failed: #{e.class}: #{e.message}"
        end
      end
    end

    # ------------------------------------------------------------------ result + quit
    def bbox
      b = @model.bounds
      return nil if b.nil? || (b.respond_to?(:empty?) && b.empty?)
      [b.min.x.to_m, b.min.y.to_m, b.min.z.to_m, b.max.x.to_m, b.max.y.to_m, b.max.z.to_m].map { |v| v.round(4) }
    rescue StandardError
      nil
    end

    def finish
      status = if @files['skp'] && @errors.empty? then 'ok'
               elsif @files['skp'] then 'partial'
               else 'failed'
               end
      pro = begin
        Sketchup.is_pro?
      rescue StandardError
        nil
      end
      done = {
        'schema' => 'constructai-sketchup-done', 'version' => 1,
        'status' => status, 'name' => @name, 'stamp' => @spec ? @spec['stamp'] : nil,
        'sketchup' => { 'version' => (Sketchup.version rescue nil), 'is_pro' => pro,
                        'ruby' => RUBY_VERSION, 'platform' => RUBY_PLATFORM },
        'counts' => @counts, 'bbox_m' => (@model ? bbox : nil),
        'files' => @files, 'errors' => @errors, 'warnings' => @warnings,
        'started_utc' => @started.iso8601, 'finished_utc' => Time.now.utc.iso8601
      }
      FileUtils.mkdir_p(@out)
      tmp = File.join(@out, 'done.json.tmp')
      File.write(tmp, JSON.pretty_generate(done))
      File.rename(tmp, File.join(@out, 'done.json')) # atomic: poller never sees half a file
      quit_sketchup
    rescue StandardError => e
      # last resort: still try to leave a trace and quit
      begin
        File.write(File.join(@out, 'done.json'), JSON.generate('status' => 'failed', 'errors' => [e.message]))
      rescue StandardError
        nil
      end
    end

    def quit_sketchup
      return if ENV['CA_SKETCHUP_KEEP_OPEN'] == '1'
      if defined?(UI) && UI.respond_to?(:start_timer)
        UI.start_timer(1.0, false) { Sketchup.quit }
      else
        Sketchup.quit
      end
    end
  end

  def self.main
    spec = ENV['CA_SKETCHUP_SPEC']
    out = ENV['CA_SKETCHUP_OUT']
    return if spec.nil? || spec.empty?
    out = File.dirname(spec) if out.nil? || out.empty?
    Builder.new(spec, out).run
  end
end

CASketchupBridge.main
