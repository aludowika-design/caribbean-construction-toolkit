# Mock of the small part of the SketchUp Ruby API that builder.rb uses.
# It RECORDS calls and fakes geometry bounds, so builder.rb can be run with plain `ruby` (2.6+) in tests.
# It is NOT SketchUp: it proves the builder's logic and call sequence, not that SketchUp accepts it.
#
# Usage:  ruby mock_sketchup.rb <lowered_spec.json> <out_dir> [builder.rb]
#   writes <out_dir>/mock_calls.json (call counts) in addition to what builder.rb writes.
# Env: CA_MOCK_FLIP_PUSHPULL=1 makes pushpull go the "wrong" way (tests the builder's correction)
#      CA_MOCK_FAIL_NAME=<object name> makes add_face fail for groups with that name (tests error handling)
require 'json'
require 'fileutils'

M_PER_INCH = 0.0254
class Numeric
  def m; self / M_PER_INCH; end      # metres -> internal inches (as SketchUp's Length)
  def to_m; self * M_PER_INCH; end
end

CA_MOCK = { calls: Hash.new(0), quit: false, flip: ENV['CA_MOCK_FLIP_PUSHPULL'] == '1',
            fail_name: ENV['CA_MOCK_FAIL_NAME'] }

module Geom
  class Point3d
    attr_reader :x, :y, :z
    def initialize(x = 0, y = 0, z = 0)
      if x.is_a?(Array) then @x, @y, @z = x else @x, @y, @z = x, y, z end
    end
    def to_a; [@x, @y, @z]; end
  end
  class Vector3d
    attr_reader :x, :y, :z
    def initialize(x = 0, y = 0, z = 0); @x, @y, @z = x, y, z; end
  end
  class Transformation
    attr_reader :v
    def self.translation(vec); new(vec); end
    def initialize(vec); @v = vec; end
  end
  class BoundingBox
    def initialize; @min = nil; @max = nil; end
    def add(p)
      a = p.to_a
      @min = @min ? [@min, a].transpose.map(&:min) : a.dup
      @max = @max ? [@max, a].transpose.map(&:max) : a.dup
    end
    def merge(o); return self if o.empty?; add(Point3d.new(*o.min.to_a)); add(Point3d.new(*o.max.to_a)); self; end
    def empty?; @min.nil?; end
    def min; Point3d.new(*@min); end
    def max; Point3d.new(*@max); end
  end
end

module Sketchup
  class Color
    def initialize(r, g, b); @c = [r, g, b]; end
  end
  class Material
    attr_accessor :color, :alpha
    attr_reader :name
    def initialize(n); @name = n; end
  end
  class Materials
    def initialize; @h = {}; end
    def add(n); CA_MOCK[:calls]['materials.add'] += 1; @h[n] = Material.new(n); end
    def count; @h.size; end
  end
  class Layer
    attr_reader :name
    def initialize(n); @name = n; end
  end
  class Layers
    def initialize; @h = {}; end
    def add(n); CA_MOCK[:calls]['layers.add'] += 1; @h[n] ||= Layer.new(n); end
    def count; @h.size; end
  end
  class Camera
    attr_reader :eye, :target
    def initialize(eye, target, up); @eye, @target = eye, target; end
  end
  class Page
    attr_reader :name
    def initialize(n); @name = n; end
  end
  class Pages
    def initialize; @a = []; end
    def add(n); CA_MOCK[:calls]['pages.add'] += 1; @a << Page.new(n); @a.last; end
    def [](i); @a[i]; end
    def count; @a.size; end
    def selected_page=(p); CA_MOCK[:calls]['pages.select'] += 1; end
  end
  class View
    attr_reader :camera
    def camera=(c); CA_MOCK[:calls]['view.camera='] += 1; @camera = c; end
    def zoom_extents; CA_MOCK[:calls]['view.zoom_extents'] += 1; self; end
    def write_image(o)
      CA_MOCK[:calls]['view.write_image'] += 1
      File.write(o[:filename], 'MOCK PNG'); true
    end
  end
  class Face
    attr_reader :pts, :extra
    def initialize(pts); @pts = pts; @extra = []; @flipped = false; end
    def normal
      # Newell's method
      nx = ny = nz = 0.0
      @pts.each_with_index do |p, i|
        q = @pts[(i + 1) % @pts.size]
        nx += (p.y - q.y) * (p.z + q.z)
        ny += (p.z - q.z) * (p.x + q.x)
        nz += (p.x - q.x) * (p.y + q.y)
      end
      s = @flipped ? -1.0 : 1.0
      Geom::Vector3d.new(nx * s, ny * s, nz * s)
    end
    def reverse!; CA_MOCK[:calls]['face.reverse!'] += 1; @flipped = !@flipped; self; end
    def pushpull(d)
      CA_MOCK[:calls]['face.pushpull'] += 1
      sgn = normal.z >= 0 ? 1.0 : -1.0
      sgn = -sgn if CA_MOCK[:flip]
      @pts.each { |p| @extra << Geom::Point3d.new(p.x, p.y, p.z + sgn * d) }
      true
    end
    def bounds_into(bb); (@pts + @extra).each { |p| bb.add(p) }; end
  end
  class Text
    attr_accessor :layer
  end
  class Group
    attr_accessor :name, :layer, :material
    attr_reader :entities
    def initialize(parent)
      @entities = Entities.new; @offset = [0, 0, 0]; @erased = false
    end
    def valid?; !@erased; end
    def erase!; @erased = true; CA_MOCK[:calls]['group.erase!'] += 1; end
    def transform!(t); CA_MOCK[:calls]['group.transform!'] += 1; v = t.v; @offset = [@offset[0] + v.x, @offset[1] + v.y, @offset[2] + v.z]; self; end
    def bounds
      bb = Geom::BoundingBox.new
      @entities.fill_bounds(bb, @offset)
      bb
    end
    def fill_into(bb, off)
      tmp = Geom::BoundingBox.new
      @entities.fill_bounds(tmp, [@offset[0] + off[0], @offset[1] + off[1], @offset[2] + off[2]])
      bb.merge(tmp) unless tmp.empty?
    end
  end
  class Entities
    def initialize; @items = []; end
    def count; @items.size; end
    def clear!; @items.clear; end
    def add_group
      CA_MOCK[:calls]['entities.add_group'] += 1
      g = Group.new(self); @items << g; g
    end
    def add_face(pts)
      CA_MOCK[:calls]['entities.add_face'] += 1
      raise ArgumentError, 'need 3+ points' if pts.size < 3
      raise ArgumentError, 'mock: forced failure' if CA_MOCK[:fail_name] && @fail_here
      f = Face.new(pts); @items << f; f
    end
    def add_text(s, p)
      CA_MOCK[:calls]['entities.add_text'] += 1
      t = Text.new; @items << t; t
    end
    def fill_bounds(bb, off)
      @items.each do |it|
        if it.is_a?(Face)
          tmp = Geom::BoundingBox.new; it.bounds_into(tmp)
          unless tmp.empty?
            bb.add(Geom::Point3d.new(tmp.min.x + off[0], tmp.min.y + off[1], tmp.min.z + off[2]))
            bb.add(Geom::Point3d.new(tmp.max.x + off[0], tmp.max.y + off[1], tmp.max.z + off[2]))
          end
        elsif it.is_a?(Group)
          it.fill_into(bb, off) unless it.instance_variable_get(:@erased)
        end
      end
    end
  end
  class Model
    attr_reader :entities, :materials, :layers, :pages, :active_view, :options
    attr_accessor :description
    def initialize
      @entities = Entities.new; @materials = Materials.new; @layers = Layers.new
      @pages = Pages.new; @active_view = View.new
      @options = { 'UnitsOptions' => { 'LengthUnit' => 0 } }
    end
    def start_operation(*a); CA_MOCK[:calls]['model.start_operation'] += 1; true; end
    def commit_operation; CA_MOCK[:calls]['model.commit_operation'] += 1; true; end
    def bounds; bb = Geom::BoundingBox.new; @entities.fill_bounds(bb, [0, 0, 0]); bb; end
    def save(path); CA_MOCK[:calls]['model.save'] += 1; File.write(path, 'MOCK SKP'); true; end
    def export(path, opts = nil); CA_MOCK[:calls]['model.export'] += 1; File.write(path, 'MOCK DAE'); true; end
  end

  @model = Model.new
  def self.active_model; @model; end
  def self.version; '99.0.0 (mock)'; end
  def self.is_pro?; true; end
  def self.quit; CA_MOCK[:calls]['quit'] += 1; CA_MOCK[:quit] = true; end
end

module UI
  def self.start_timer(sec, repeat, &blk); CA_MOCK[:calls]['ui.start_timer'] += 1; blk.call; end
end

# fail injection: make add_face fail inside the group whose name equals CA_MOCK_FAIL_NAME
if CA_MOCK[:fail_name]
  class Sketchup::Group
    alias_method :orig_name_set, :name=
    def name=(n)
      orig_name_set(n)
      @entities.instance_variable_set(:@fail_here, true) if n == CA_MOCK[:fail_name]
    end
  end
end

if $0 == __FILE__
  spec, out = ARGV[0], ARGV[1]
  builder = ARGV[2] || File.join(File.dirname(File.expand_path(__FILE__)), 'builder.rb')
  abort 'usage: ruby mock_sketchup.rb <lowered_spec.json> <out_dir> [builder.rb]' unless spec && out
  FileUtils.mkdir_p(out)
  ENV['CA_SKETCHUP_SPEC'] = File.expand_path(spec)
  ENV['CA_SKETCHUP_OUT'] = File.expand_path(out)
  at_exit { File.write(File.join(out, 'mock_calls.json'), JSON.pretty_generate(CA_MOCK[:calls].merge('quit_called' => CA_MOCK[:quit]))) }
  load builder
end
