export default function Image({
  src,
  alt,
  ...rest
}: { src: string; alt: string } & Record<string, unknown>) {
  return <img src={src} alt={alt} {...rest} />;
}
