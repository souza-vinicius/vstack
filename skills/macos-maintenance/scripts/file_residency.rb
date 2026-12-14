require_relative 'common'
require 'fiddle/import'

if ARGV.empty? || ARGV.include?('--help')
  puts 'Usage: ruby file_residency.rb -- /absolute/file [...] (metadata only, no page touching; max 64 files)'
  exit(ARGV.empty? ? 1 : 0)
end
MacAudit.macos!
files = ARGV.first == '--' ? ARGV.drop(1) : ARGV
abort 'Provide between 1 and 64 explicit regular file paths.' unless files.size.between?(1, 64)
module Residency
  extend Fiddle::Importer
  dlload '/usr/lib/libSystem.B.dylib'
  extern 'int getpagesize()'
  extern 'void* mmap(void*, size_t, int, int, int, long long)'
  extern 'int mincore(void*, size_t, void*)'
  extern 'int munmap(void*, size_t)'
end
page = Residency.getpagesize
seen = {}
results = files.map do |path|
  begin
    raise ArgumentError, 'Absolute path required' unless path.start_with?('/')
    raise ArgumentError, 'Not a regular file' unless File.stat(path).file?
    # NONBLOCK prevents a supplied FIFO/device from hanging before fstat.
    File.open(path, File::RDONLY | File::NONBLOCK) do |file|
      stat = file.stat
      raise ArgumentError, 'Not a regular file' unless stat.file?
      key = [stat.dev, stat.ino]
      next({path: path, duplicate_of: seen[key]}) if seen.key?(key)
      seen[key] = path
      size = stat.size
      resident = 0
      # Bounded chunks keep address-space and result-vector overhead small.
      offset = 0
      while offset < size
        length = [size - offset, 256 * 1024 * 1024].min
        mapping = Residency.mmap(nil, length, 1, 1, file.fileno, offset)
        failed = (1 << (Fiddle::SIZEOF_VOIDP * 8)) - 1
        raise SystemCallError.new('mmap', Fiddle.last_error) if [-1, failed].include?(mapping.to_i)
        begin
          pages = (length + page - 1) / page
          vec = Fiddle::Pointer.malloc(pages, Fiddle::RUBY_FREE)
          if Residency.mincore(mapping, length, vec) != 0
            raise SystemCallError.new('mincore', Fiddle.last_error)
          end
          resident += vec.to_s(pages).each_byte.count { |b| (b & 1) != 0 } * page
        ensure
          Residency.munmap(mapping, length)
        end
        offset += length
      end
      {path: path, size_bytes: size, resident_page_bytes: resident,
       changed_during_query: file.stat.size != size || file.stat.mtime != stat.mtime}
    end
  rescue SystemCallError, ArgumentError => e
    {path: path, error: e.class.name}
  end
end
puts JSON.pretty_generate({
  measured_at: Time.now.iso8601, page_bytes: page, files: results,
  resident_page_bytes_sum: results.sum { |r| r.fetch(:resident_page_bytes, 0) },
  caveats: ['No contents were read/touched; mappings incur small metadata costs.',
            'Residency changes during collection; this is not a model-loading detector.',
            'Totals round to pages; APFS clones may share pages despite different inodes.']
})
